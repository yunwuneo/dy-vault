from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CreatorWork, ImportBatch, ImportItem, MediaAsset, Work, utc_now
from app.importers.creator_matcher import (
    DIRECTORY_MISMATCH,
    MATCH_WARNINGS,
    PRIMARY_ROLES,
    CreatorIndex,
    detect_creator,
    match_creator,
)
from app.importers.models import Group, SourceError
from app.importers.parsers import allowed_share, clean_text, numeric_id, published
from app.importers.sources import SourceReader
from app.repositories.works_repo import WorksRepository
from app.storage.layout import is_local_work_id

IMPORTABLE = ("new", "merge_missing")
UNSELECTABLE = ("conflict", "error")
_DIFF_FIELD_NAMES = {
    "hashtags_json": "hashtags",
    "hashtags_text": "hashtags",
    "published_at_unix": "published_at",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def local_identity(
    reader: SourceReader, group: Group, deadline: float, canceled: Callable[[], bool]
) -> tuple[str, list[str]]:
    slides = [asset for asset in group.media if asset.role == "image_slide"]
    primary = slides or next(
        (
            [asset]
            for role in ("video_primary", "audio_bgm")
            for asset in group.media
            if asset.role == role
        ),
        [],
    )
    if not primary:
        raise SourceError("NO_PRIMARY_MEDIA", "No supported primary media was found")
    digests = []
    for asset in primary:
        digest = hashlib.sha256()
        with reader.open(asset.source) as source:
            while data := source.read(1024 * 1024):
                if canceled():
                    raise SourceError("IMPORT_CANCELED", "Import scan was canceled")
                if time.monotonic() >= deadline:
                    raise SourceError("SCAN_TIMEOUT", "Source scan timed out")
                digest.update(data)
        digests.append(digest.hexdigest())
    digests.sort()
    overall = (
        hashlib.sha256(("album:v1\n" + "\n".join(digests)).encode()).hexdigest()
        if slides
        else digests[0]
    )
    return overall, digests


def make_item(
    batch_id: int,
    reader: SourceReader,
    group: Group,
    deadline: float,
    canceled: Callable[[], bool],
    *,
    batch: ImportBatch | None = None,
    strip_root: str | None = None,
) -> ImportItem:
    meta = group.metadata
    identity = meta.aweme_id
    id_source = meta.id_source
    digest, digests = None, []
    error = group.error_code
    if not identity and not error:
        try:
            digest, digests = local_identity(reader, group, deadline, canceled)
            identity, id_source = "local_" + digest[:16], "content_sha256"
        except SourceError as exc:
            if exc.code in {"IMPORT_CANCELED", "SCAN_TIMEOUT"}:
                raise
            error = exc.code
    now = utc_now()
    fields = {
        key: value
        for key, value in meta.fields.items()
        if value is not None
        and value != ""
        and value != []
        and (type(value) is not float or abs(value) < 10**30)
    }
    metadata_only = not group.media
    if metadata_only:
        meta.warnings.add("NO_MEDIA_FILES")
    files_by_path = {asset.source.rel_path: asset for asset in group.media}
    files = []
    for file in group.files:
        asset = files_by_path.get(file.rel_path)
        files.append(
            {
                **asdict(file),
                "role": asset.role if asset else None,
                "sort_order": asset.order if asset else 0,
                "extension": asset.extension if asset else None,
                "mime_type": asset.mime_type if asset else None,
            }
        )
    data = {
        "fields": fields,
        "raw_refs": {key: [file.rel_path, list(ref)] for key, (file, ref) in meta.raw_refs.items()},
        "historical": sorted(meta.historical),
        "primary_digests": digests,
        "work_type": meta.work_type,
        "batch_duplicate": group.duplicate,
        "base_error": error,
        "metadata_only": metadata_only,
    }
    item = ImportItem(
        batch_id=batch_id,
        group_key=group.key,
        detected_aweme_id=identity,
        effective_aweme_id=identity,
        id_source=id_source,
        is_local_id=int(is_local_work_id(identity)),
        detected_format=meta.detected_format,
        confidence=meta.confidence,
        work_type=meta.work_type,
        match_status="error" if error else "new",
        selected=0,
        commit_status="pending",
        display_title=fields.get("desc_text", ""),
        author_nickname=fields.get("author_nickname", ""),
        published_at=fields.get("published_at"),
        total_source_bytes=sum(file.size for file in group.files),
        primary_sha256=digest,
        parsed_metadata_json=_json(data),
        overrides_json=None,
        files_json=_json(files),
        diff_json="{}",
        warnings_json=_json(sorted(meta.warnings)),
        error_code=error,
        error_message="Source files could not be prepared" if error else None,
        created_at=now,
        updated_at=now,
    )
    if batch is not None and batch.target_mode == "creator":
        refresh_detected_creator(item, batch, strip_root, files=files, fields=fields)
    return item


def refresh_detected_creator(
    item: ImportItem,
    batch: ImportBatch,
    strip_root: str | None,
    *,
    files: list[dict] | None = None,
    fields: dict | None = None,
) -> None:
    detected = detect_creator(
        files if files is not None else json.loads(item.files_json),
        fields if fields is not None else json.loads(item.parsed_metadata_json)["fields"],
        source_subpath=batch.source_subpath,
        strip_root=strip_root,
    )
    item.detected_creator_source = detected.source
    item.detected_creator_sec_uid = detected.sec_uid
    item.detected_creator_name = detected.name
    item.detected_creator_key = detected.key
    warnings = set(json.loads(item.warnings_json))
    warnings.discard(DIRECTORY_MISMATCH)
    if detected.warning:
        warnings.add(detected.warning)
    item.warnings_json = _json(sorted(warnings))


def effective_metadata(item: ImportItem) -> tuple[dict, dict, str, str | None]:
    data = json.loads(item.parsed_metadata_json)
    overrides = json.loads(item.overrides_json or "{}")
    fields = {
        **data["fields"],
        **{key: value for key, value in overrides.items() if key not in {"aweme_id", "work_type"}},
    }
    if "published_at" in overrides:
        stamp = published(overrides["published_at"])
        if stamp:
            fields["published_at_unix"] = int(datetime.fromisoformat(stamp).timestamp())
    return (
        data,
        fields,
        overrides.get("work_type", data["work_type"]),
        overrides.get(
            "aweme_id",
            item.detected_aweme_id,
        ),
    )


def normalize_overrides(values: dict) -> dict:
    normalized = {key: value for key, value in values.items() if value is not None}
    for key in ("title", "display_title"):
        if key in normalized:
            normalized.setdefault("desc_text", normalized.pop(key))
    for key in ("desc_text", "author_nickname"):
        if key in normalized:
            normalized[key] = clean_text(normalized[key], 4096 if key == "desc_text" else 256) or ""
    if "published_at" in normalized:
        stamp = published(normalized["published_at"])
        if stamp is None:
            raise ValueError("Invalid published_at override")
        normalized["published_at"] = stamp
    if "share_url" in normalized:
        url = allowed_share(normalized["share_url"])
        if url is None:
            raise ValueError("Invalid Douyin URL")
        normalized["share_url"] = url
    if "hashtags" in normalized:
        normalized["hashtags"] = list(
            dict.fromkeys(
                tag.lstrip("#")
                for value in normalized["hashtags"]
                if (tag := clean_text(value, 128)) and tag != "#"
            )
        )
    return normalized


def proposed_roles(files: list[dict]) -> set[tuple[str, int]]:
    keys = {(file["role"], file["sort_order"]) for file in files if file["role"]}
    if any(role in {"image_slide", "video_primary"} for role, _ in keys):
        keys.add(("cover_origin", 0))
    if ("cover_origin", 0) in keys:
        keys.add(("cover_thumb", 0))
    return keys


async def _find_content(session: AsyncSession, digests: list[str], album: bool) -> Work | None:
    if not digests:
        return None
    roles = ("image_slide",) if album else ("video_primary", "audio_bgm")
    candidates = [
        work_id
        for work_id in await session.scalars(
            select(MediaAsset.work_id)
            .where(
                MediaAsset.status == "ready",
                MediaAsset.sha256.is_not(None),
                MediaAsset.sha256 == digests[0],
                MediaAsset.role.in_(roles),
            )
            .distinct()
            .order_by(MediaAsset.work_id)
        )
    ]
    for work_id in candidates:
        if album:
            found = list(
                await session.scalars(
                    select(MediaAsset.sha256)
                    .where(
                        MediaAsset.work_id == work_id,
                        MediaAsset.role == "image_slide",
                        MediaAsset.status == "ready",
                    )
                    .order_by(MediaAsset.sha256)
                )
            )
            if found != digests:
                continue
        work = await session.get(Work, work_id)
        if work and work.platform == "douyin":
            return work
    return None


async def replan(
    session: AsyncSession,
    item: ImportItem,
    *,
    check_batch: bool = False,
    default_selected: bool = False,
    batch: ImportBatch | None = None,
    creator_index: CreatorIndex | None = None,
    display_names: dict[str, str] | None = None,
    seen: dict[str, str | None] | None = None,
    duplicate_reason: str | None = None,
) -> None:
    data, fields, work_type, identity = effective_metadata(item)
    files = json.loads(item.files_json)
    item.effective_aweme_id = identity
    item.is_local_id = int(is_local_work_id(identity))
    item.work_type = work_type
    item.display_title = fields.get("desc_text", "")
    item.author_nickname = fields.get("author_nickname", "")
    item.published_at = fields.get("published_at")
    warnings = set(json.loads(item.warnings_json))
    warnings.discard("MATCHED_BY_CONTENT_SHA256")
    warnings.discard("DUPLICATE_IN_BATCH")
    error = data["base_error"]
    status, reason = "new", None
    item.matched_work_id = None
    diff = {}
    creator_target = None
    if batch is not None and batch.target_mode == "creator":
        assert creator_index is not None and display_names is not None
        warnings.difference_update(MATCH_WARNINGS)
        creator_target = match_creator(
            creator_index,
            strategy=batch.creator_strategy,
            override=json.loads(item.creator_override_json or "{}"),
            default_creator_id=batch.default_creator_id,
            default_creator_name=batch.default_creator_name,
            detected_sec_uid=item.detected_creator_sec_uid,
            detected_name=item.detected_creator_name,
            display_names=display_names,
        )
        warnings.update(creator_target.warnings)
    if error or identity is None:
        status, reason = "error", error or "NO_PRIMARY_MEDIA"
    elif "CONFLICTING_AWEME_IDS" in warnings and "aweme_id" not in json.loads(
        item.overrides_json or "{}"
    ):
        status, reason = "conflict", "CONFLICTING_AWEME_IDS"
    elif check_batch and await session.scalar(
        select(ImportItem.id)
        .where(
            ImportItem.batch_id == item.batch_id,
            ImportItem.id != item.id,
            ImportItem.effective_aweme_id == identity,
            ImportItem.match_status.in_(IMPORTABLE),
        )
        .limit(1)
    ):
        if data["batch_duplicate"] and identity == item.detected_aweme_id:
            status, reason = "duplicate_skip", "DUPLICATE_IN_BATCH"
            warnings.add(reason)
        else:
            status, reason = "conflict", "DUPLICATE_AWEME_ID_IN_BATCH"
    else:
        work = await session.scalar(
            select(Work).where(Work.platform == "douyin", Work.aweme_id == identity)
        )
        content_match = None
        if item.is_local_id:
            content_match = await _find_content(
                session, data["primary_digests"], work_type in {"image_album", "live_album"}
            )
        existing = content_match or work
        assets = (
            list(await session.scalars(select(MediaAsset).where(MediaAsset.work_id == existing.id)))
            if existing
            else []
        )
        ready = {(asset.role, asset.sort_order) for asset in assets if asset.status == "ready"}
        downloading = {
            (asset.role, asset.sort_order) for asset in assets if asset.status == "downloading"
        }
        proposed = proposed_roles(files)
        if ("cover_origin", 0) in ready:
            proposed.add(("cover_thumb", 0))
        missing_assets = proposed - ready - downloading
        if downloading & proposed:
            warnings.add("ASSET_DOWNLOADING")
        missing_fields = WorksRepository.import_metadata(existing, fields)
        if existing and (
            existing.work_type == "unknown"
            and work_type != "unknown"
            or (existing.work_type, work_type) == ("image_album", "live_album")
        ):
            missing_fields["work_type"] = work_type
        refs = (
            data["raw_refs"] if identity == item.detected_aweme_id and not item.is_local_id else {}
        )
        will_initial = bool({"raw_full", "raw_initial", "raw_latest"} & refs.keys()) and (
            existing is None or not existing.has_raw_initial
        )
        will_latest = bool({"raw_full", "raw_initial", "raw_latest"} & refs.keys()) and (
            existing is None or not existing.has_raw_latest
        )
        will_source = existing is None or not existing.has_import_source
        if existing:
            item.matched_work_id = existing.id
            if content_match:
                status, reason = "duplicate_skip", "MATCHED_BY_CONTENT_SHA256"
                warnings.add(reason)
            elif missing_assets or missing_fields or will_initial or will_latest or will_source:
                status, reason = "merge_missing", "MISSING_ARCHIVE_DATA"
            else:
                status, reason = "duplicate_skip", "ALREADY_ARCHIVED"
        if (
            work
            and item.is_local_id
            and content_match is None
            and any(
                asset.role in PRIMARY_ROLES and asset.status == "ready" and asset.sha256 is not None
                for asset in assets
            )
        ):
            status, reason = "conflict", "LOCAL_ID_CONTENT_MISMATCH"
        if existing and existing.work_type not in {"unknown", work_type} and work_type != "unknown":
            compatible = {existing.work_type, work_type} <= {"image_album", "live_album"}
            if not compatible and not content_match:
                status, reason = "conflict", "WORK_TYPE_MISMATCH"
        if status in IMPORTABLE and seen is not None and identity in seen:
            if identity == item.detected_aweme_id == seen[identity]:
                status, reason = "duplicate_skip", "DUPLICATE_IN_BATCH"
            else:
                status, reason = "conflict", "DUPLICATE_AWEME_ID_IN_BATCH"
        if duplicate_reason is not None and status not in UNSELECTABLE:
            status, reason = "duplicate_skip", duplicate_reason
        if reason == "DUPLICATE_IN_BATCH":
            warnings.add(reason)
        will_write = status in IMPORTABLE
        diff = {
            "existing_work_id": existing.id if existing else None,
            "existing_aweme_id": existing.aweme_id if existing else None,
            "missing_assets": [
                {"role": role, "sort_order": order} for role, order in sorted(missing_assets)
            ],
            "existing_assets": [
                {"role": role, "sort_order": order} for role, order in sorted(ready)
            ],
            "missing_fields": sorted({_DIFF_FIELD_NAMES.get(key, key) for key in missing_fields}),
            "will_write_raw_initial": will_initial and will_write,
            "will_write_raw_latest": will_latest and will_write,
            "will_write_import_source": will_source and will_write,
        }
    if creator_target is not None:
        if creator_target.action == "unassigned" and status not in UNSELECTABLE:
            status, reason = "conflict", creator_target.reason
            for field in diff:
                if field.startswith("will_write_"):
                    diff[field] = False
            warnings.discard("DUPLICATE_IN_BATCH")
        diff["will_attach_creator"] = status == "duplicate_skip" and (
            creator_target.creator_id is None
            or item.matched_work_id is None
            or not await session.scalar(
                select(CreatorWork.has_local_source).where(
                    CreatorWork.creator_id == creator_target.creator_id,
                    CreatorWork.work_id == item.matched_work_id,
                )
            )
        )
        item.creator_action, item.creator_group_key = (
            creator_target.action,
            creator_target.group_key,
        )
        item.target_creator_id, item.target_creator_name = (
            creator_target.creator_id,
            creator_target.name,
        )
    if seen is not None and identity and status in IMPORTABLE:
        seen[identity] = item.detected_aweme_id
    item.diff_json = _json(diff)
    item.match_status, item.match_reason = status, reason
    item.warnings_json = _json(sorted(warnings))
    item.error_code = reason if status == "error" else None
    item.error_message = "Source files could not be prepared" if status == "error" else None
    if status in UNSELECTABLE:
        item.selected = 0
    elif default_selected:
        item.selected = int(status in IMPORTABLE and not data["metadata_only"])


def valid_override_id(item: ImportItem, value: str) -> bool:
    return value == item.detected_aweme_id or numeric_id(value) == value

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ASSET_ROLES,
    ASSET_STATUSES,
    AVAILABILITIES,
    SOURCE_TYPES,
    WORK_TYPES,
    Account,
    ChangeLog,
    Collection,
    CollectionItem,
    MediaAsset,
    SyncJob,
    Work,
    WorkRelation,
    WorkSnapshot,
    format_utc,
    parse_utc,
    utc_now,
)
from app.db.session import DatabaseManager
from app.repositories import work_query
from app.repositories.work_meta import export_committed_work, statistics
from app.security.redaction import redact_mapping, redact_text
from app.security.url_guard import DOUYIN_ALLOWED_DOMAINS, sanitize_and_validate_url
from app.services.url_resolver import extract_aweme_id_from_url
from app.storage.atomic import run_file_io
from app.storage.exporter import (
    is_valid_full_payload,
    write_raw_initial_once,
    write_raw_latest,
    write_raw_tombstone,
)
from app.storage.layout import LibraryLayout, asset_filename, media_extension, validate_aweme_id

logger = logging.getLogger(__name__)

_REQUIRED_ROLES = {
    "video": {"video_primary", "cover_origin"},
    "image_album": {"image_slide", "live_photo_video", "audio_bgm", "cover_origin"},
    "live_album": {"image_slide", "live_photo_video", "audio_bgm", "cover_origin"},
}
_TERMINAL_ASSETS = {"ready", "failed", "unavailable"}
_TOMBSTONE_STATES = {
    "deleted_upstream",
    "private_upstream",
    "story_25_filtered",
    "restricted_upstream",
    "missing_from_source",
}
_METADATA_FIELDS = {
    "desc_text",
    "hashtags",
    "author_sec_uid",
    "author_uid",
    "author_unique_id",
    "author_nickname",
    "author_signature",
    "music_id",
    "music_title",
    "music_author",
    "ip_label",
    "duration_ms",
    "image_count",
    "live_photo_count",
    "primary_width",
    "primary_height",
    "primary_codec",
    "is_h265",
    "primary_bitrate",
    "primary_fps",
    "digg_count",
    "comment_count",
    "collect_count",
    "share_count",
    "published_at",
    "published_at_unix",
    "share_url",
}
_ASSET_FIELDS = {
    "rel_path",
    "mime_type",
    "file_size_bytes",
    "sha256",
    "width",
    "height",
    "duration_ms",
    "video_codec",
    "audio_codec",
    "bitrate",
    "fps",
    "gear_name",
    "is_h265",
    "probe_json",
    "last_error",
}


@dataclass(frozen=True)
class AssetCandidate:
    role: str
    sort_order: int = 0
    urls: tuple[str, ...] = ()
    headers: Mapping[str, str] | None = None
    gear_name: str | None = None
    status: str = "pending"


def calculate_archive_status(
    work_type: str, assets: Iterable[MediaAsset], *, is_stub: bool = False
) -> str:
    required = _REQUIRED_ROLES.get(work_type, set())
    states = {asset.status for asset in assets if asset.role in required}
    if is_stub or not states or states == {"unavailable"}:
        return "metadata_only"
    if states == {"ready"}:
        return "archived"
    if states == {"pending"}:
        return "pending"
    if states & {"pending", "downloading"}:
        return "downloading"
    return "partial" if "ready" in states else "failed"


def record_change(session: AsyncSession, entity: str, row_id: int, op: str, now: str) -> None:
    session.add(ChangeLog(entity_type=entity, entity_id=row_id, op=op, changed_at=now))


def _snapshot(
    session: AsyncSession, work: Work, reason: str, now: str, raw_sha: str | None
) -> None:
    session.add(
        WorkSnapshot(
            work_id=work.id,
            reason=reason,
            availability=work.availability,
            desc_text=work.desc_text,
            author_nickname=work.author_nickname,
            stats_json=json.dumps(statistics(work)),
            raw_sha256=raw_sha,
            captured_at=now,
        )
    )


def _normalize_metadata(fields: Mapping[str, Any]) -> dict[str, Any]:
    normalized = {}
    for key, value in fields.items():
        if value is None or value == "":
            continue
        if key == "hashtags":
            if not isinstance(value, (list, tuple)) or any(
                not isinstance(item, str) for item in value
            ):
                raise ValueError("hashtags must be a list of strings")
            if value:
                normalized["hashtags_json"] = json.dumps(value, ensure_ascii=False)
                normalized["hashtags_text"] = " ".join(value)
        elif key == "published_at":
            normalized[key] = format_utc(parse_utc(value) if isinstance(value, str) else value)
        elif key in {"author_uid", "music_id"}:
            normalized[key] = str(value)
        elif key == "is_h265":
            normalized[key] = int(bool(value))
        else:
            normalized[key] = value
    return normalized


def _payload_metadata(payload: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "desc_text": payload.get("desc"),
        "ip_label": payload.get("ip_label"),
        "share_url": payload.get("share_url"),
    }
    author = payload.get("author")
    if isinstance(author, Mapping):
        fields.update(
            {
                f"author_{key}": author.get(key)
                for key in (
                    "sec_uid",
                    "uid",
                    "unique_id",
                    "nickname",
                    "signature",
                )
            }
        )
    music = payload.get("music")
    if isinstance(music, Mapping):
        fields.update({f"music_{key}": music.get(key) for key in ("id", "title", "author")})
    stats = payload.get("statistics")
    if isinstance(stats, Mapping):
        fields.update(
            {
                key: stats.get(key)
                for key in ("digg_count", "comment_count", "collect_count", "share_count")
            }
        )
    unix = payload.get("create_time")
    if type(unix) is int and unix > 0:
        fields.update(published_at_unix=unix, published_at=datetime.fromtimestamp(unix, UTC))
    if isinstance(payload.get("images"), list):
        fields["image_count"] = len(payload["images"])
    return fields


class WorksRepository:
    def __init__(self, db: DatabaseManager, layout: LibraryLayout) -> None:
        self.db = db
        self.layout = layout
        self._ingest_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def ingest_lock(self, aweme_id: str) -> asyncio.Lock:
        validate_aweme_id(aweme_id)
        return self._ingest_locks.setdefault(aweme_id, asyncio.Lock())

    @staticmethod
    def is_ingest_placeholder(work: Work) -> bool:
        return (
            bool(work.is_stub)
            and work.archive_status == "pending"
            and not (work.has_raw_initial or work.has_raw_latest)
        )

    @asynccontextmanager
    async def archive_transaction(
        self,
    ) -> AsyncIterator[tuple[AsyncSession, set[int]]]:
        affected = set()

        async def export_after_commit(session: AsyncSession) -> None:
            for work_id in sorted(affected):
                work = await session.get(Work, work_id)
                try:
                    await export_committed_work(session, self.layout, work)
                except OSError as exc:
                    logger.warning("Could not export metadata for work %s (%s)", work_id, exc)

        async with self.db.write_transaction(after_commit=export_after_commit) as session:
            yield session, affected

    async def get_work(self, work_id: int) -> Work | None:
        async with self.db.read_session() as session:
            return await session.get(Work, work_id)

    async def list_works(self, **filters: Any) -> work_query.WorksPage:
        async with self.db.read_session() as session:
            return await work_query.list_works(session, **filters)

    async def upsert_work(
        self,
        aweme_id: str,
        payload: Mapping[str, Any],
        *,
        platform: str = "douyin",
        work_type: str | None = None,
        availability: str | None = None,
        upstream_reason: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        assets: Iterable[AssetCandidate] = (),
    ) -> Work:
        validate_aweme_id(aweme_id)
        payload_id = payload.get("aweme_id")
        if payload_id is not None and str(payload_id) != aweme_id:
            raise ValueError("Payload belongs to a different work")
        kind = work_type if work_type is not None else payload.get("work_type", "unknown")
        observed = (
            availability if availability is not None else payload.get("availability", "active")
        )
        if kind not in WORK_TYPES or observed not in AVAILABILITIES:
            raise ValueError("Invalid work type or availability")
        valid = is_valid_full_payload(payload, availability=observed, work_type=kind)
        if metadata and metadata.keys() - _METADATA_FIELDS:
            raise ValueError("Unknown work metadata fields")
        candidates = {(asset.role, asset.sort_order): asset for asset in assets} if valid else {}
        for candidate in candidates.values():
            if candidate.role not in ASSET_ROLES or candidate.status not in {
                "pending", "unavailable"
            }:
                raise ValueError("Invalid asset candidate")
            indexed = candidate.role in {"image_slide", "live_photo_video"}
            if (indexed and candidate.sort_order < 1) or (not indexed and candidate.sort_order != 0):
                raise ValueError("Invalid asset candidate order")

        identity = (Work.platform == platform, Work.aweme_id == aweme_id)
        # Serialize sidecar publication and DB commits for this work in the single worker.
        async with self.ingest_lock(aweme_id):
            async with self.db.read_session() as session:
                existing = await session.scalar(select(Work).where(*identity))
                existing_rel_dir = existing.storage_rel_dir if existing is not None else None
                values = {}
                if existing is None or valid:
                    fields = _payload_metadata(payload)
                    fields.update(
                        {
                            key: value
                            for key, value in (metadata or {}).items()
                            if value is not None and value != ""
                        }
                    )
                    values = _normalize_metadata(fields)
                storage_rel_dir = existing_rel_dir
                published_at = values.get("published_at")
                published = parse_utc(published_at) if published_at else None
                if existing is None or (
                    published is not None
                    and self.is_ingest_placeholder(existing)
                    and await self._can_move_placeholder(session, existing)
                ):
                    storage_rel_dir = self.layout.compute_work_rel_dir(aweme_id, published)
                collision = select(Work.id).where(Work.storage_rel_dir == storage_rel_dir)
                if storage_rel_dir != existing_rel_dir and await session.scalar(collision) is not None:
                    raise ValueError("Archive path already belongs to a different platform")

            directory = self.layout.work_dir(storage_rel_dir, aweme_id=aweme_id)
            raw_sha = None
            if valid:
                await run_file_io(
                    write_raw_initial_once,
                    directory,
                    payload,
                    availability=observed,
                    work_type=kind,
                )
                raw_sha = await run_file_io(
                    write_raw_latest,
                    directory,
                    payload,
                    availability=observed,
                    work_type=kind,
                )
            elif existing_rel_dir is None or observed in _TOMBSTONE_STATES:
                raw_sha = await run_file_io(write_raw_tombstone, directory, payload)

            async with self.archive_transaction() as (session, affected):
                now = utc_now()
                work = await session.scalar(select(Work).where(*identity))
                fresh = work is None
                if fresh:
                    if existing_rel_dir is not None:
                        raise RuntimeError("Work was removed while publishing archive files")
                    if await session.scalar(collision) is not None:
                        raise ValueError("Archive path already belongs to a different platform")
                    work = Work(
                        platform=platform,
                        aweme_id=aweme_id,
                        work_type=kind,
                        availability=observed if valid or observed != "active" else "unknown",
                        is_stub=int(not valid),
                        first_seen_at=now,
                        created_at=now,
                        archive_status="metadata_only",
                        storage_rel_dir=storage_rel_dir,
                    )
                    session.add(work)
                elif work.storage_rel_dir != (existing_rel_dir or storage_rel_dir):
                    raise RuntimeError("Work directory changed while publishing archive files")
                elif work.storage_rel_dir != storage_rel_dir:
                    if await session.scalar(collision) is not None:
                        raise ValueError("Archive path already belongs to a different platform")
                    work.storage_rel_dir = storage_rel_dir

                previous_availability = work.availability
                previous_metadata = work.desc_text, work.author_nickname
                recovering_stub = not fresh and bool(work.is_stub) and valid
                if fresh or valid:
                    for key, value in values.items():
                        setattr(work, key, value)
                work.last_seen_at = work.updated_at = now
                if valid:
                    work.work_type = kind
                    work.availability = "active"
                    work.is_stub = 0
                    work.disappeared_at = work.upstream_reason = None
                    work.has_raw_initial = work.has_raw_latest = 1
                    work.raw_latest_sha256 = raw_sha
                    await session.flush()
                    await self._upsert_candidates(session, work, candidates, now)
                    await self.recalculate_archive(session, work, now)
                elif fresh or observed in _TOMBSTONE_STATES:
                    if work.is_stub:
                        work.archive_status = "metadata_only"
                    if observed in _TOMBSTONE_STATES:
                        work.availability = observed
                    if work.availability != "active":
                        work.disappeared_at = work.disappeared_at or now
                    if upstream_reason:
                        work.upstream_reason = redact_text(upstream_reason)

                await session.flush()
                availability_changed = recovering_stub or previous_availability != work.availability
                reason = None
                first_payload = recovering_stub and not await session.scalar(
                    select(WorkSnapshot.id).where(WorkSnapshot.work_id == work.id).limit(1)
                )
                if fresh or first_payload:
                    reason = "initial"
                elif availability_changed:
                    reason = "availability_changed"
                elif previous_metadata != (work.desc_text, work.author_nickname):
                    reason = "metadata_changed"
                if reason:
                    _snapshot(session, work, reason, now, raw_sha or work.raw_latest_sha256)
                record_change(
                    session, "work", work.id, "state_changed" if availability_changed else "upsert", now
                )
                affected.add(work.id)
        return work

    async def _can_move_placeholder(self, session: AsyncSession, work: Work) -> bool:
        ready_asset = await session.scalar(
            select(MediaAsset.id)
            .where(MediaAsset.work_id == work.id, MediaAsset.status == "ready")
            .limit(1)
        )
        if ready_asset is not None:
            return False

        def has_raw_files() -> bool:
            directory = self.layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
            return any(
                (directory / f"raw_{variant}.json").exists(follow_symlinks=False)
                for variant in ("initial", "latest", "tombstone")
            )

        return not await run_file_io(has_raw_files)

    @staticmethod
    def _complete_candidates(
        work: Work,
        candidates: dict[tuple[str, int], AssetCandidate],
        existing: set[tuple[str, int]],
    ) -> list[AssetCandidate]:
        required = {("cover_origin", 0)}
        if work.work_type == "video":
            required.add(("video_primary", 0))
        else:
            required.update(("image_slide", order) for order in range(1, work.image_count + 1))
            required.update(
                ("image_slide", order) for role, order in candidates if role == "live_photo_video"
            )
        for role, order in sorted(required - candidates.keys() - existing):
            candidates[(role, order)] = AssetCandidate(role, order, status="unavailable")
        return list(candidates.values())

    async def _upsert_candidates(
        self,
        session: AsyncSession,
        work: Work,
        candidates: dict[tuple[str, int], AssetCandidate],
        now: str,
    ) -> None:
        found = {
            (asset.role, asset.sort_order): asset
            for asset in (
                await session.scalars(
                    select(MediaAsset).where(MediaAsset.work_id == work.id),
                )
            ).all()
        }
        for candidate in self._complete_candidates(work, candidates, set(found)):
            key = candidate.role, candidate.sort_order
            asset = found.get(key)
            if asset is not None and asset.status in {"ready", "downloading"}:
                continue
            if (
                asset is None
                and work.work_type != "video"
                and candidate.role == "audio_bgm"
                and not candidate.urls
            ):
                continue
            if asset is None:
                asset = MediaAsset(
                    work_id=work.id, role=candidate.role, sort_order=candidate.sort_order
                )
                session.add(asset)
            changed = asset.status != candidate.status
            asset.status = candidate.status
            asset.candidate_urls_json = json.dumps(candidate.urls)
            asset.required_headers_json = json.dumps(
                {
                    key: value
                    for key, value in (candidate.headers or {}).items()
                    if key.lower() in {"referer", "user-agent"}
                }
            )
            if candidate.gear_name:
                asset.gear_name = candidate.gear_name
            if changed and asset.status == "pending":
                asset.last_error = None
            asset.updated_at = now
            if changed and asset.status in _TERMINAL_ASSETS:
                record_change(session, "work", work.id, "upsert", now)

    @staticmethod
    async def recalculate_archive(session: AsyncSession, work: Work, now: str) -> None:
        assets = (
            await session.scalars(select(MediaAsset).where(MediaAsset.work_id == work.id))
        ).all()
        work.archive_status = calculate_archive_status(
            work.work_type, assets, is_stub=bool(work.is_stub)
        )
        work.total_size_bytes = sum(
            (asset.file_size_bytes or 0) for asset in assets if asset.status == "ready"
        )
        if work.archive_status == "archived" and work.archived_at is None:
            work.archived_at = now

    async def set_asset_status(self, asset_id: int, status: str, **fields: Any) -> MediaAsset:
        async with self.archive_transaction() as (session, affected):
            asset = await self.update_asset_in_transaction(
                session, affected, asset_id, status, **fields
            )
        return asset

    async def update_asset_in_transaction(
        self,
        session: AsyncSession,
        affected: set[int],
        asset_id: int,
        status: str,
        **fields: Any,
    ) -> MediaAsset:
        if status not in ASSET_STATUSES or fields.keys() - _ASSET_FIELDS:
            raise ValueError("Invalid asset update")
        asset = await session.get(MediaAsset, asset_id)
        if asset is None:
            raise LookupError("Asset does not exist")
        if asset.status == "ready":
            return asset
        work = await session.get(Work, asset.work_id)
        affected.add(work.id)

        previous_status = asset.status
        previous_archive = work.archive_status
        now = utc_now()
        if status == "ready":
            relative = Path(fields.get("rel_path") or "")
            size = fields.get("file_size_bytes")
            sha256 = fields.get("sha256")
            if (
                not relative.is_relative_to(work.storage_rel_dir)
                or type(size) is not int
                or size <= 0
                or not re.fullmatch(r"[0-9a-f]{64}", sha256 or "")
                or not fields.get("mime_type")
            ):
                raise ValueError(
                    "A ready asset requires its canonical file path, MIME, size and digest"
                )
            path = self.layout.work_file(self.layout.root / relative)
            if not path.is_file() or path.stat().st_size != size:
                raise ValueError("Ready asset is absent or its size differs from the archived file")
            with path.open("rb") as file:
                extension = media_extension(fields["mime_type"], file.read(64))
            expected = Path(work.storage_rel_dir) / asset_filename(
                asset.role, asset.sort_order, extension
            )
            if relative != expected:
                raise ValueError("Ready asset path does not match its role and file signature")
            fields["rel_path"] = relative.as_posix()
            fields["mime_type"] = fields["mime_type"].partition(";")[0].strip().lower()
            fields["last_error"] = None
            asset.candidate_urls_json = "[]"
        elif fields.get("rel_path"):
            relative = Path(fields["rel_path"])
            if not relative.is_relative_to(work.storage_rel_dir):
                raise ValueError("Asset path must belong to its work")
            fields["rel_path"] = (
                self.layout.work_file(self.layout.root / relative)
                .relative_to(self.layout.root)
                .as_posix()
            )
        if fields.get("last_error"):
            fields["last_error"] = redact_text(fields["last_error"])
        if "is_h265" in fields:
            fields["is_h265"] = int(bool(fields["is_h265"]))
        for key, value in fields.items():
            setattr(asset, key, value)
        asset.status = status
        asset.updated_at = work.updated_at = now
        if status == "ready":
            dimensions = (("primary_width", asset.width), ("primary_height", asset.height))
            media_fields = ()
            if asset.role == "video_primary":
                media_fields = dimensions + (
                    ("duration_ms", asset.duration_ms),
                    ("primary_codec", asset.video_codec),
                    ("is_h265", asset.is_h265),
                    ("primary_bitrate", asset.bitrate),
                    ("primary_fps", asset.fps),
                )
            elif asset.role == "image_slide" and asset.sort_order == 1:
                media_fields = dimensions
            for field, value in media_fields:
                if value is not None:
                    setattr(work, field, value)
        await self.recalculate_archive(session, work, now)
        if previous_archive != work.archive_status or (
            previous_status != status and status in _TERMINAL_ASSETS
        ):
            record_change(session, "work", work.id, "upsert", now)
        return asset

    @staticmethod
    async def _sort_position(
        session: AsyncSession,
        model,
        filters: tuple,
        current: int | None,
        job_id: int | None,
        offset_in_scope: int | None,
        backfill: bool,
    ) -> int | None:
        if backfill:
            if offset_in_scope is not None:
                raise ValueError("Backfill assigns the tail position")
            if current is not None:
                return current
            last = await session.scalar(select(func.max(model.sort_position)).where(*filters))
            return last + 1 if last is not None else 0
        if offset_in_scope is not None:
            if job_id is None or job_id < 1 or not 0 <= offset_in_scope < 1_000_000:
                raise ValueError(
                    "A head sort position requires a job and an offset below 1,000,000"
                )
            return -job_id * 1_000_000 + offset_in_scope
        return current

    @staticmethod
    def _seen(row, now: str, job_id: int | None) -> None:
        row.state = "present"
        row.removed_at = None
        row.last_seen_at = now
        if job_id is not None:
            row.last_seen_job_id = job_id

    async def upsert_work_relation(
        self,
        account_id: int,
        work_id: int,
        source_type: str,
        *,
        job_id: int | None = None,
        offset_in_scope: int | None = None,
        backfill: bool = False,
        source_input_url: str | None = None,
    ) -> WorkRelation:
        if (
            source_type not in SOURCE_TYPES
            or source_input_url is not None
            and source_type != "manual_url"
        ):
            raise ValueError("Invalid work relation source")
        async with self.archive_transaction() as (session, affected):
            now = utc_now()
            if source_input_url:
                canonical = sanitize_and_validate_url(
                    source_input_url, allowed_domains=DOUYIN_ALLOWED_DOMAINS
                )
                resolved = extract_aweme_id_from_url(canonical)
                work = await session.get(Work, work_id)
                if not resolved or work is None or resolved[0] != work.aweme_id:
                    raise ValueError("Manual source URL must identify the archived work")
                source_input_url = resolved[1]
            filters = (
                WorkRelation.account_id == account_id,
                WorkRelation.source_type == source_type,
            )
            relation = await session.scalar(
                select(WorkRelation).where(*filters, WorkRelation.work_id == work_id)
            )
            if relation is None:
                relation = WorkRelation(
                    account_id=account_id,
                    work_id=work_id,
                    source_type=source_type,
                    first_seen_at=now,
                )
                session.add(relation)
            relation.sort_position = await self._sort_position(
                session,
                WorkRelation,
                filters,
                relation.sort_position,
                job_id,
                offset_in_scope,
                backfill,
            )
            state_changed = relation.state == "removed_from_source"
            self._seen(relation, now, job_id)
            if source_input_url:
                relation.source_input_url = source_input_url
            await session.flush()
            record_change(
                session,
                "work_relation",
                relation.id,
                "state_changed" if state_changed else "upsert",
                now,
            )
            affected.add(work_id)
        return relation

    async def upsert_collection(
        self,
        account_id: int,
        remote_id: str,
        name: str,
        *,
        job_id: int | None = None,
        description: str | None = None,
        reported_item_count: int | None = None,
        cover_rel_path: str | None = None,
        raw_meta: Mapping[str, Any] | None = None,
    ) -> Collection:
        if cover_rel_path is not None:
            cover = self.layout.resolve_safe_path(cover_rel_path)
            cover_rel_path = cover.relative_to(self.layout.root).as_posix()
        async with self.archive_transaction() as (session, affected):
            now = utc_now()
            collection = await session.scalar(
                select(Collection).where(
                    Collection.account_id == account_id,
                    Collection.remote_id == remote_id,
                )
            )
            if collection is None:
                collection = Collection(
                    account_id=account_id, remote_id=remote_id, first_seen_at=now
                )
                session.add(collection)
            changed = collection.state == "removed_from_source"
            refresh_items = changed or collection.name != name
            collection.name = name
            collection.updated_at = now
            self._seen(collection, now, job_id)
            if description is not None:
                collection.description = description
            if reported_item_count is not None:
                collection.reported_item_count = reported_item_count
            if cover_rel_path is not None:
                collection.cover_rel_path = cover_rel_path
            if raw_meta is not None:
                collection.raw_meta_json = json.dumps(redact_mapping(raw_meta), ensure_ascii=False)
            await session.flush()
            record_change(
                session, "collection", collection.id, "state_changed" if changed else "upsert", now
            )
            if refresh_items:
                affected.update(
                    await session.scalars(
                        select(CollectionItem.work_id).where(
                            CollectionItem.collection_id == collection.id,
                        )
                    )
                )
        return collection

    async def upsert_collection_item(
        self,
        collection_id: int,
        work_id: int,
        *,
        job_id: int | None = None,
        offset_in_scope: int | None = None,
        backfill: bool = False,
    ) -> CollectionItem:
        async with self.archive_transaction() as (session, affected):
            now = utc_now()
            filters = (CollectionItem.collection_id == collection_id,)
            item = await session.scalar(
                select(CollectionItem).where(*filters, CollectionItem.work_id == work_id)
            )
            if item is None:
                item = CollectionItem(
                    collection_id=collection_id, work_id=work_id, first_seen_at=now
                )
                session.add(item)
            item.sort_position = await self._sort_position(
                session,
                CollectionItem,
                filters,
                item.sort_position,
                job_id,
                offset_in_scope,
                backfill,
            )
            changed = item.state == "removed_from_source"
            self._seen(item, now, job_id)
            await session.flush()
            record_change(
                session, "collection_item", item.id, "state_changed" if changed else "upsert", now
            )
            affected.add(work_id)
        return item

    async def reconcile_deep_scan(
        self,
        job_id: int,
        *,
        completed: bool,
        completed_sources: Iterable[str] | None = None,
        catalog_completed: bool = False,
        completed_collection_ids: Iterable[int] | None = None,
        settle_availability: bool = True,
        write_missing_tombstones: bool = False,
    ) -> set[int]:
        """Apply the difference after a complete, non-anomalous scan and return missing work IDs."""
        if not completed:
            return set()
        sources = set() if completed_sources is None else set(completed_sources)
        collection_ids = set() if completed_collection_ids is None else set(completed_collection_ids)
        async with self.archive_transaction() as (session, affected):
            job = await session.get(SyncJob, job_id)
            if job is None:
                raise LookupError("Sync job does not exist")
            if job.mode != "deep" or job.status not in {"running", "succeeded"} or job.error_code:
                return set()
            if job.scope == "all" and settle_availability:
                account = await session.get(Account, job.account_id)
                required = set(json.loads(account.sync_scopes_json))
                if required - (sources | ({"collections"} if catalog_completed else set())):
                    return set()
                if "collections" in required:
                    observed = set(
                        await session.scalars(
                            select(Collection.id).where(
                                Collection.account_id == job.account_id,
                                Collection.last_seen_job_id == job.id,
                                Collection.state == "present",
                            )
                        )
                    )
                    if observed - collection_ids:
                        return set()
            elif job.scope in {"like", "bookmark"}:
                if completed_sources is not None and not sources:
                    return set()
                if catalog_completed or collection_ids or sources - {job.scope}:
                    raise ValueError("Scan dimensions must belong to the sync job")
                sources.add(job.scope)
            elif job.scope == "collections":
                if sources:
                    raise ValueError("Collection sync cannot settle other dimensions")
            elif job.scope == "single_collection":
                if completed_collection_ids is not None and not collection_ids:
                    return set()
                target = int(job.target_ref)
                if sources or catalog_completed or collection_ids - {target}:
                    raise ValueError("Scan dimensions must belong to the selected collection")
                collection_ids.add(target)
            elif job.scope != "all":
                return set()
            if sources - {"like", "bookmark"}:
                raise ValueError("Only list sources can be reconciled")
            if not (sources or catalog_completed or collection_ids):
                return set()
            now = utc_now()
            await self._reconcile_relations(
                session,
                affected,
                job,
                sources,
                catalog_completed,
                collection_ids,
                now,
            )
            if not settle_availability:
                return set()
            previously_removed = None
            if job.scope == "all" and write_missing_tombstones:
                # An earlier all-scope run may have reconciled healthy dimensions
                # while deferring availability because one dimension looked anomalous.
                previously_removed = or_(
                    select(WorkRelation.id).where(
                        WorkRelation.work_id == Work.id, WorkRelation.account_id == job.account_id,
                        WorkRelation.source_type.in_(sources),
                        WorkRelation.state == "removed_from_source",
                    ).exists(),
                    select(CollectionItem.id).join(Collection).where(
                        CollectionItem.work_id == Work.id, Collection.account_id == job.account_id,
                        or_(
                            CollectionItem.collection_id.in_(collection_ids)
                            & (CollectionItem.state == "removed_from_source"),
                            (Collection.state == "removed_from_source") if catalog_completed else False,
                        ),
                    ).exists(),
                )
            return await self._settle_missing(
                session, affected, now, previously_removed=previously_removed,
                write_tombstones=write_missing_tombstones,
            )

    @staticmethod
    async def _reconcile_relations(
        session: AsyncSession,
        affected: set[int],
        job: SyncJob,
        sources: set[str],
        catalog_completed: bool,
        collection_ids: set[int],
        now: str,
    ) -> None:
        if catalog_completed:
            # A disappeared parent preserves its item snapshots verbatim.
            parents = (
                await session.scalars(
                    select(Collection).where(
                        Collection.account_id == job.account_id,
                        Collection.state == "present",
                        or_(
                            Collection.last_seen_job_id.is_(None),
                            Collection.last_seen_job_id != job.id,
                        ),
                    )
                )
            ).all()
            for collection in parents:
                collection.state = "removed_from_source"
                collection.removed_at = collection.updated_at = now
                record_change(session, "collection", collection.id, "state_changed", now)
                affected.update(
                    await session.scalars(
                        select(CollectionItem.work_id).where(
                            CollectionItem.collection_id == collection.id,
                        )
                    )
                )
        for model, entity, scopes in (
            (
                WorkRelation,
                "work_relation",
                (
                    WorkRelation.account_id == job.account_id,
                    WorkRelation.source_type.in_(sources),
                ),
            ),
            (
                CollectionItem,
                "collection_item",
                (
                    CollectionItem.collection_id.in_(
                        select(Collection.id).where(
                            Collection.account_id == job.account_id,
                            Collection.id.in_(collection_ids),
                            Collection.state == "present",
                        ),
                    ),
                ),
            ),
        ):
            rows = (
                await session.scalars(
                    select(model).where(
                        *scopes,
                        model.state == "present",
                        or_(model.last_seen_job_id.is_(None), model.last_seen_job_id != job.id),
                    )
                )
            ).all()
            for row in rows:
                row.state = "removed_from_source"
                row.removed_at = now
                affected.add(row.work_id)
                record_change(session, entity, row.id, "state_changed", now)

    async def _settle_missing(
        self,
        session: AsyncSession,
        affected: set[int],
        now: str,
        *,
        previously_removed=None,
        write_tombstones: bool = False,
    ) -> set[int]:
        if not affected and previously_removed is None:
            return set()
        direct = select(WorkRelation.id).where(
            WorkRelation.work_id == Work.id,
            WorkRelation.source_type != "manual_url",
        )
        any_collection = select(CollectionItem.id).where(CollectionItem.work_id == Work.id)
        present_collection = (
            select(CollectionItem.id)
            .join(Collection)
            .where(
                CollectionItem.work_id == Work.id,
                CollectionItem.state == "present",
                Collection.state == "present",
            )
        )
        candidates = Work.id.in_(affected)
        if previously_removed is not None:
            candidates = or_(candidates, previously_removed)
        rows = (
            await session.scalars(
                select(Work).where(
                    candidates,
                    Work.availability == "active",
                    or_(direct.exists(), any_collection.exists()),
                    ~direct.where(WorkRelation.state == "present").exists(),
                    ~present_collection.exists(),
                )
            )
        ).all()
        for work in rows:
            work.availability = "missing_from_source"
            work.disappeared_at = work.updated_at = now
            work.upstream_reason = "missing_from_source"
            _snapshot(session, work, "availability_changed", now, raw_sha=None)
            record_change(session, "work", work.id, "state_changed", now)
            affected.add(work.id)
            if write_tombstones:
                directory = self.layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
                tombstone = self.layout.work_file(directory / "raw_tombstone.json")
                if not tombstone.is_file():
                    await run_file_io(write_raw_tombstone, directory, {
                        "aweme_id": work.aweme_id, "availability": "missing_from_source",
                        "disappeared_at": now,
                    })
        return {work.id for work in rows}

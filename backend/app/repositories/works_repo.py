from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.normalizer import UNSUPPORTED_ARTICLE, is_article_item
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
    Creator,
    CreatorWork,
    DownloadTask,
    MediaAsset,
    SyncJob,
    SystemEvent,
    Work,
    WorkInteraction,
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
from app.storage.layout import (
    LibraryLayout,
    asset_filename,
    is_local_work_id,
    media_extension,
    validate_archive_work_id,
    validate_aweme_id,
)
from app.storage.manager import StorageManager, StorageUnavailableError, StorageWriteFrozenError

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


async def clear_asset_retries(
    session: AsyncSession, asset_id: int, *, except_task_id: int | None = None,
) -> None:
    statement = update(DownloadTask).where(
        DownloadTask.asset_id == asset_id, DownloadTask.next_retry_at.is_not(None),
    )
    if except_task_id is not None:
        statement = statement.where(DownloadTask.id != except_task_id)
    await session.execute(statement.values(next_retry_at=None))


async def clear_work_retries(session: AsyncSession, work_ids: list[int]) -> None:
    if work_ids:
        await session.execute(update(DownloadTask).where(
            DownloadTask.work_id.in_(work_ids), DownloadTask.next_retry_at.is_not(None),
        ).values(next_retry_at=None))


class WorksRepository:
    def __init__(self, db: DatabaseManager, layout: StorageManager | LibraryLayout) -> None:
        self.db = db
        self.storage = layout if isinstance(layout, StorageManager) else StorageManager.from_layout(layout)
        self._work_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._meta_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self._ingest_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    @property
    def layout(self) -> LibraryLayout:
        return self.storage.layout

    def _writable_layout(self, layout: LibraryLayout | None) -> LibraryLayout:
        current = self.storage.require_writable_layout()
        if layout is not None and layout != current:
            raise StorageWriteFrozenError()
        return layout or current

    def work_lock(self, aweme_id: str) -> asyncio.Lock:
        return self._work_locks.setdefault(validate_archive_work_id(aweme_id), asyncio.Lock())

    def ingest_lock(self, aweme_id: str) -> asyncio.Lock:
        validate_archive_work_id(aweme_id)
        return self._ingest_locks.setdefault(aweme_id, asyncio.Lock())

    @staticmethod
    def is_ingest_placeholder(work: Work) -> bool:
        return (
            bool(work.is_stub)
            and work.archive_status == "pending"
            and not (work.has_raw_initial or work.has_raw_latest or work.has_import_source)
        )

    @asynccontextmanager
    async def archive_transaction(
        self, *, layout: LibraryLayout | None = None,
    ) -> AsyncIterator[tuple[AsyncSession, set[int]]]:
        affected = set()
        snapshot = layout or (self.layout if self.storage.is_writable else None)

        async def export_after_commit(session: AsyncSession) -> None:
            if snapshot is not None:
                for work_id in sorted(affected):
                    await self._export_meta(work_id, session, layout=snapshot)

        async with self.db.write_transaction(after_commit=export_after_commit) as session:
            yield session, affected

    async def _export_meta(
        self, work_id: int, session: AsyncSession, *, layout: LibraryLayout | None = None,
    ) -> None:
        async with self._meta_locks.setdefault(work_id, asyncio.Lock()):
            if not self.storage.is_writable:
                return
            snapshot = layout or self.layout
            work = await session.get(Work, work_id, populate_existing=True)
            if work is None or not self.storage.is_writable or snapshot != self.layout:
                return
            try:
                await self.storage.verify_writable_layout(snapshot)
                await export_committed_work(session, snapshot, work)
            except (StorageUnavailableError, StorageWriteFrozenError):
                return
            except OSError as exc:
                self.storage.schedule_io_recheck(exc, root=snapshot.root)
                logger.warning(
                    "Could not export metadata for work %s (%s)", work_id,
                    redact_text(exc.strerror or str(exc)),
                )

    async def refresh_work_meta(self, work_id: int) -> None:
        async with self.db.read_session() as session:
            await self._export_meta(work_id, session)

    async def get_work(self, work_id: int) -> Work | None:
        async with self.db.read_session() as session:
            return await session.get(Work, work_id)

    async def list_works(self, **filters: Any) -> work_query.WorksPage:
        async with self.db.read_session() as session:
            return await work_query.list_works(session, **filters)

    async def ignore_unsupported_work(self, work_id: int, reason: str = UNSUPPORTED_ARTICLE) -> None:
        """Settle unsupported work while the caller holds its download lock."""
        async with self.archive_transaction() as (session, affected):
            work = await session.get(Work, work_id)
            if work is None or is_local_work_id(work.aweme_id):
                return
            now = utc_now()
            await session.execute(
                update(DownloadTask)
                .where(
                    DownloadTask.work_id == work_id,
                    DownloadTask.status.in_(("queued", "failed", "url_expired")),
                )
                .values(
                    status="canceled",
                    next_retry_at=None,
                    error_code=None,
                    last_error="Ignored unsupported Douyin article work",
                    finished_at=now,
                    updated_at=now,
                )
            )
            assets = await session.execute(
                update(MediaAsset)
                .where(MediaAsset.work_id == work_id, MediaAsset.status.in_(("pending", "failed")))
                .values(status="unavailable", updated_at=now)
            )
            await session.execute(
                update(SystemEvent)
                .where(
                    SystemEvent.work_id == work_id,
                    SystemEvent.category == "download",
                    SystemEvent.level.in_(("warning", "error")),
                    SystemEvent.acknowledged_at.is_(None),
                )
                .values(acknowledged_at=now)
            )
            previous = work.archive_status, work.upstream_reason
            work.upstream_reason = redact_text(reason)
            await self.recalculate_archive(session, work, now)
            if assets.rowcount or previous != (work.archive_status, work.upstream_reason):
                work.updated_at = now
                record_change(session, "work", work_id, "upsert", now)
                affected.add(work_id)

    def _has_article_payload(self, layout: LibraryLayout, work: Work) -> bool:
        try:
            directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
        except ValueError:
            return False
        for name in ("raw_latest.json", "raw_initial.json"):
            try:
                path = layout.work_file(directory / name)
                with open(
                    path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
                ) as source:
                    payload = json.load(source)
            except (FileNotFoundError, ValueError, RecursionError):
                continue
            if isinstance(payload, Mapping):
                return is_article_item(payload)
        return False

    async def ignore_article_if_needed(self, work: Work) -> bool:
        if is_local_work_id(work.aweme_id):
            return False
        try:
            lock = self.work_lock(work.aweme_id)
        except ValueError:
            return False
        async with lock:
            unsupported = work.upstream_reason == UNSUPPORTED_ARTICLE
            if not unsupported and self.storage.is_readable:
                try:
                    async with self.storage.track_read() as layout:
                        unsupported = await run_file_io(self._has_article_payload, layout, work)
                except OSError as exc:
                    await self.storage.report_io_error(exc, root=layout.root)
                except StorageUnavailableError:
                    pass
            if unsupported:
                await self.ignore_unsupported_work(work.id)
                return True
        return False

    async def cleanup_ignored_article_works(self) -> None:
        unfinished = select(DownloadTask.id).where(
            DownloadTask.work_id == Work.id,
            or_(
                DownloadTask.status.in_(("queued", "running")),
                DownloadTask.next_retry_at.is_not(None),
            ),
        ).exists()
        query = select(Work).where(
            Work.platform == "douyin",
            ~Work.aweme_id.startswith("local_", autoescape=True),
            or_(Work.archive_status.in_(("pending", "failed", "partial")), unfinished),
        )
        async with self.db.read_session() as session:
            candidates = (await session.scalars(query)).all()
        for work in candidates:
            await self.ignore_article_if_needed(work)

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
        layout = self.storage.require_writable_layout()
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
            await self.storage.verify_writable_layout(layout)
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
                    and await self._can_move_placeholder(session, existing, layout)
                ):
                    storage_rel_dir = layout.compute_work_rel_dir(aweme_id, published)
                collision = select(Work.id).where(Work.storage_rel_dir == storage_rel_dir)
                if storage_rel_dir != existing_rel_dir and await session.scalar(collision) is not None:
                    raise ValueError("Archive path already belongs to a different platform")

            self._writable_layout(layout)
            try:
                directory = await run_file_io(layout.work_dir, storage_rel_dir, aweme_id=aweme_id)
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
            except OSError as exc:
                await self.storage.report_io_error(exc, root=layout.root)
                if not self.storage.is_writable:
                    self.storage.require_writable_layout()
                raise

            async with self.archive_transaction(layout=layout) as (session, affected):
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
                if observed in _TOMBSTONE_STATES:
                    await clear_work_retries(session, [work.id])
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

    async def _can_move_placeholder(
        self, session: AsyncSession, work: Work, layout: LibraryLayout,
    ) -> bool:
        ready_asset = await session.scalar(
            select(MediaAsset.id)
            .where(MediaAsset.work_id == work.id, MediaAsset.status == "ready")
            .limit(1)
        )
        if ready_asset is not None:
            return False

        def has_archive_sidecars() -> bool:
            directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
            return any(
                (directory / name).exists(follow_symlinks=False)
                for name in (
                    "raw_initial.json", "raw_latest.json", "raw_tombstone.json", "import_source.json"
                )
            )

        return not await run_file_io(has_archive_sidecars)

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
                if asset.status == "unavailable":
                    await clear_asset_retries(session, asset.id)
                record_change(session, "work", work.id, "upsert", now)

    @staticmethod
    async def recalculate_archive(session: AsyncSession, work: Work, now: str) -> None:
        assets = (
            await session.scalars(select(MediaAsset).where(MediaAsset.work_id == work.id))
        ).all()
        ready = [asset for asset in assets if asset.status == "ready"]
        if work.upstream_reason == UNSUPPORTED_ARTICLE:
            work.archive_status = "archived" if ready else "metadata_only"
        else:
            work.archive_status = calculate_archive_status(
                work.work_type, assets, is_stub=bool(work.is_stub)
            )
        work.total_size_bytes = sum(asset.file_size_bytes or 0 for asset in ready)
        if work.archive_status == "archived" and work.archived_at is None:
            work.archived_at = now

    async def set_asset_status(self, asset_id: int, status: str, **fields: Any) -> MediaAsset:
        layout = self.storage.require_writable_layout() if status == "ready" or fields.get("rel_path") else None
        if layout is not None:
            await self.storage.verify_writable_layout(layout)
        async with self.archive_transaction(layout=layout) as (session, affected):
            asset = await self.update_asset_in_transaction(
                session, affected, asset_id, status, layout=layout, **fields,
            )
        return asset

    async def update_asset_in_transaction(
        self,
        session: AsyncSession,
        affected: set[int],
        asset_id: int,
        status: str,
        *,
        layout: LibraryLayout | None = None,
        **fields: Any,
    ) -> MediaAsset:
        if status not in ASSET_STATUSES or fields.keys() - _ASSET_FIELDS:
            raise ValueError("Invalid asset update")
        asset = await session.get(MediaAsset, asset_id)
        if asset is None:
            raise LookupError("Asset does not exist")
        if status in {"ready", "unavailable"}:
            await clear_asset_retries(session, asset.id)
        if asset.status == "ready":
            return asset
        work = await session.get(Work, asset.work_id)
        affected.add(work.id)

        previous_status = asset.status
        previous_archive = work.archive_status
        now = utc_now()
        if status == "ready":
            layout = self._writable_layout(layout)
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
            def read_extension() -> str:
                path = layout.work_file(layout.root / relative)
                if not path.is_file() or path.stat().st_size != size:
                    raise ValueError("Ready asset is absent or its size differs from the archived file")
                with path.open("rb") as file:
                    return media_extension(fields["mime_type"], file.read(64))

            extension = await run_file_io(read_extension)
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
            layout = self._writable_layout(layout)
            path = await run_file_io(layout.work_file, layout.root / relative)
            fields["rel_path"] = path.relative_to(layout.root).as_posix()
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

    @staticmethod
    def import_metadata(work: Work | None, metadata: Mapping[str, Any]) -> dict[str, Any]:
        fields = _normalize_metadata({key: value for key, value in metadata.items()
                                      if key in _METADATA_FIELDS})
        if work is None:
            return fields
        return {
            key: value for key, value in fields.items()
            if getattr(work, key) in (None, "")
            or key == "hashtags_json" and work.hashtags_json == "[]"
            or key in {"image_count", "live_photo_count"} and value and not getattr(work, key)
            or key == "is_h265" and value and work.primary_codec is None and not work.is_h265
        }

    @staticmethod
    async def attach_import_relation(session: AsyncSession, work_id: int, now: str) -> bool:
        relation = await session.scalar(select(WorkRelation).where(
            WorkRelation.work_id == work_id, WorkRelation.account_id.is_(None),
            WorkRelation.source_type == "local_import",
        ))
        if relation is not None and relation.state == "present":
            return False
        restored = relation is not None
        if relation is None:
            relation = WorkRelation(work_id=work_id, source_type="local_import", first_seen_at=now)
            session.add(relation)
        WorksRepository._seen(relation, now, None)
        await session.flush()
        record_change(session, "work_relation", relation.id, "state_changed" if restored else "upsert", now)
        return True

    async def import_work(
        self, session: AsyncSession, affected: set[int], *, aweme_id: str, storage_rel_dir: str,
        work_type: str, metadata: Mapping[str, Any],
        prepared: dict[tuple[str, int], dict[str, Any]],
        historical: Iterable[tuple[str, int]], has_raw_initial: bool, raw_latest_sha: str | None,
        has_import_source: bool, layout: LibraryLayout | None = None,
    ) -> tuple[Work, bool, list[DownloadTask], list[str]]:
        """Commit the prepared import while the caller holds both per-work locks."""
        validate_archive_work_id(aweme_id)
        layout = self._writable_layout(layout)
        await run_file_io(layout.work_dir, storage_rel_dir, aweme_id=aweme_id)
        now = utc_now()
        work = await session.scalar(select(Work).where(
            Work.platform == "douyin", Work.aweme_id == aweme_id,
        ))
        created = work is None
        fields = self.import_metadata(work, metadata)
        if created:
            work = Work(
                aweme_id=aweme_id, work_type=work_type, storage_rel_dir=storage_rel_dir,
                first_seen_at=now, last_seen_at=now,
            )
            session.add(work)
            await session.flush()
        elif work.storage_rel_dir != storage_rel_dir:
            raise ValueError("Import archive directory changed during preparation")
        if work.work_type == "unknown" or (work.work_type, work_type) == ("image_album", "live_album"):
            work.work_type = work_type
        for key, value in fields.items():
            setattr(work, key, value)
        if has_raw_initial:
            work.has_raw_initial = 1
        if raw_latest_sha is not None and not work.has_raw_latest:
            work.has_raw_latest = 1
            work.raw_latest_sha256 = raw_latest_sha
        if has_import_source:
            work.has_import_source = 1

        assets = {(row.role, row.sort_order): row for row in await session.scalars(
            select(MediaAsset).where(MediaAsset.work_id == work.id)
        )}
        expected = set(historical) | prepared.keys()
        if work.work_type in _REQUIRED_ROLES:
            expected.add(("cover_origin", 0))
        if work.work_type == "video":
            expected.add(("video_primary", 0))
        elif work.work_type in {"image_album", "live_album"}:
            expected.update(("image_slide", order) for order in range(1, max(work.image_count, 1) + 1))
            expected.update(
                ("image_slide", order)
                for role, order in expected | assets.keys()
                if role == "live_photo_video"
            )
        canceled = []
        warnings = []
        for role, order in sorted(expected):
            key = (role, order)
            asset = assets.get(key)
            values = prepared.get(key)
            if asset is not None:
                if asset.status == "downloading" and values is not None:
                    warnings.append("ASSET_DOWNLOADING")
                if values is None or asset.status in {"ready", "downloading"}:
                    continue
            else:
                asset = MediaAsset(work_id=work.id, role=role, sort_order=order)
                session.add(asset)
                await session.flush()
            if values is not None:
                for field, value in values.items():
                    setattr(asset, field, int(bool(value)) if field == "is_h265" else value)
                asset.last_error = None
                for task in await session.scalars(select(DownloadTask).where(
                    DownloadTask.asset_id == asset.id, DownloadTask.status == "queued",
                )):
                    task.status = "canceled"
                    task.error_code = "USER_CANCELED"
                    task.last_error = "Fulfilled by local import"
                    task.updated_at = task.finished_at = now
                    canceled.append(task)
            asset.status = "ready" if values is not None else "unavailable"
            await clear_asset_retries(session, asset.id)
            asset.candidate_urls_json = "[]"
            asset.required_headers_json = "{}"
            asset.updated_at = now

        if any(role in {"video_primary", "image_slide", "audio_bgm"} for role, _ in prepared):
            work.is_stub = 0
        await session.flush()
        await self.recalculate_archive(session, work, now)
        if work.work_type == "unknown" and any(role == "audio_bgm" for role, _ in prepared):
            work.archive_status = "archived"
            work.archived_at = work.archived_at or now
        work.updated_at = now
        await self.attach_import_relation(session, work.id, now)
        if created or has_raw_initial and not await session.scalar(
            select(WorkSnapshot.id).where(WorkSnapshot.work_id == work.id, WorkSnapshot.reason == "initial")
        ):
            _snapshot(session, work, "initial", now, raw_latest_sha)
        record_change(session, "work", work.id, "upsert", now)
        affected.add(work.id)
        return work, created, canceled, warnings

    async def upsert_work_relation(
        self,
        account_id: int | None,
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
            or (source_type == "local_import") != (account_id is None)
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
                WorkRelation.account_id.is_(None) if account_id is None
                else WorkRelation.account_id == account_id,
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
            if source_type in {"like", "bookmark"} and account_id is not None:
                work = await session.get(Work, work_id)
                if work is not None:
                    await self._apply_upstream_interaction(
                        session,
                        account_id,
                        work,
                        now,
                        liked=True if source_type == "like" else None,
                        bookmarked=True if source_type == "bookmark" else None,
                    )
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

    @staticmethod
    async def _get_interaction(
        session: AsyncSession, account_id: int | None, work_id: int
    ) -> WorkInteraction | None:
        owner = (
            WorkInteraction.account_id.is_(None)
            if account_id is None
            else WorkInteraction.account_id == account_id
        )
        return await session.scalar(
            select(WorkInteraction).where(owner, WorkInteraction.work_id == work_id)
        )

    @classmethod
    async def _apply_upstream_interaction(
        cls,
        session: AsyncSession,
        account_id: int,
        work: Work,
        now: str,
        *,
        liked: bool | None = None,
        bookmarked: bool | None = None,
        clear_present_relations: bool = False,
    ) -> WorkInteraction | None:
        if liked is None and bookmarked is None:
            return None
        row = await cls._get_interaction(session, account_id, work.id)
        is_active = work.availability == "active" and not is_local_work_id(work.aweme_id)
        if not is_active:
            # Unavailable videos keep the state stored in ReDou; only seed a missing row
            # when an upstream list first reveals an already-unavailable stub.
            if row is None:
                if not (liked is True or bookmarked is True):
                    return None
                row = WorkInteraction(
                    account_id=account_id,
                    work_id=work.id,
                    liked=int(liked is True),
                    bookmarked=int(bookmarked is True),
                    liked_updated_at=now if liked is True else None,
                    bookmarked_updated_at=now if bookmarked is True else None,
                    liked_sync_status="upstream_unavailable" if liked is True else "local_only",
                    bookmarked_sync_status=(
                        "upstream_unavailable" if bookmarked is True else "local_only"
                    ),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                await session.flush()
                return row
            changed = False
            if liked is not None and row.liked_sync_status not in {
                "upstream_unavailable",
                "local_only",
            }:
                row.liked_sync_status = "upstream_unavailable"
                changed = True
            if bookmarked is not None and row.bookmarked_sync_status not in {
                "upstream_unavailable",
                "local_only",
            }:
                row.bookmarked_sync_status = "upstream_unavailable"
                changed = True
            if changed:
                row.updated_at = now
                await session.flush()
            return row

        if row is None:
            if not (liked is True or bookmarked is True):
                return None
            row = WorkInteraction(
                account_id=account_id,
                work_id=work.id,
                liked=int(liked is True),
                bookmarked=int(bookmarked is True),
                liked_updated_at=now if liked is not None else None,
                bookmarked_updated_at=now if bookmarked is not None else None,
                liked_sync_status="synced" if liked is not None else "local_only",
                bookmarked_sync_status="synced" if bookmarked is not None else "local_only",
                liked_synced_at=now if liked is not None else None,
                bookmarked_synced_at=now if bookmarked is not None else None,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.flush()
            return row

        changed = False
        if liked is not None:
            next_liked = int(liked)
            local_override = row.liked_sync_status == "local_only" and row.liked_updated_at is not None
            if local_override and row.liked != next_liked:
                # Preserve explicit local-only toggle made while upstream write sync is disabled.
                pass
            else:
                if row.liked != next_liked:
                    row.liked = next_liked
                    row.liked_updated_at = now
                    changed = True
                if row.liked_sync_status != "synced" or row.liked_synced_at is None:
                    row.liked_sync_status = "synced"
                    changed = True
                row.liked_synced_at = now
        if bookmarked is not None:
            next_bookmarked = int(bookmarked)
            local_override = (
                row.bookmarked_sync_status == "local_only"
                and row.bookmarked_updated_at is not None
            )
            if local_override and row.bookmarked != next_bookmarked:
                pass
            else:
                if row.bookmarked != next_bookmarked:
                    row.bookmarked = next_bookmarked
                    row.bookmarked_updated_at = now
                    changed = True
                if row.bookmarked_sync_status != "synced" or row.bookmarked_synced_at is None:
                    row.bookmarked_sync_status = "synced"
                    changed = True
                row.bookmarked_synced_at = now
        if (
            row.liked_sync_status != "sync_failed"
            and row.bookmarked_sync_status != "sync_failed"
            and row.last_sync_error is not None
        ):
            row.last_sync_error = None
            changed = True
        if changed:
            row.updated_at = now

        if clear_present_relations:
            for source_type, observed in (("like", liked), ("bookmark", bookmarked)):
                if observed is False:
                    rel = await session.scalar(
                        select(WorkRelation).where(
                            WorkRelation.account_id == account_id,
                            WorkRelation.work_id == work.id,
                            WorkRelation.source_type == source_type,
                            WorkRelation.state == "present",
                        )
                    )
                    if rel is not None:
                        rel.state = "removed_from_source"
                        rel.removed_at = now
                        record_change(session, "work_relation", rel.id, "state_changed", now)
        await session.flush()
        return row

    async def sync_upstream_interaction(
        self,
        account_id: int,
        work_id: int,
        *,
        liked: bool | None = None,
        bookmarked: bool | None = None,
        clear_present_relations: bool = True,
    ) -> WorkInteraction | None:
        if liked is None and bookmarked is None:
            return None
        async with self.archive_transaction() as (session, affected):
            work = await session.get(Work, work_id)
            if work is None:
                return None
            now = utc_now()
            previous_state = await self._get_interaction(session, account_id, work_id)
            before = (
                (
                    previous_state.liked,
                    previous_state.bookmarked,
                    previous_state.liked_sync_status,
                    previous_state.bookmarked_sync_status,
                )
                if previous_state is not None
                else None
            )
            row = await self._apply_upstream_interaction(
                session,
                account_id,
                work,
                now,
                liked=liked,
                bookmarked=bookmarked,
                clear_present_relations=clear_present_relations,
            )
            after = (
                (row.liked, row.bookmarked, row.liked_sync_status, row.bookmarked_sync_status)
                if row is not None
                else None
            )
            if before != after:
                record_change(session, "work", work.id, "upsert", now)
                affected.add(work.id)
        return row

    async def set_local_interaction(
        self,
        account_id: int | None,
        work_id: int,
        *,
        liked: bool | None = None,
        bookmarked: bool | None = None,
        liked_sync_status: str | None = None,
        bookmarked_sync_status: str | None = None,
        last_sync_error: str | None = None,
        clear_last_sync_error: bool = False,
    ) -> WorkInteraction:
        async with self.archive_transaction() as (session, affected):
            work = await session.get(Work, work_id)
            if work is None:
                raise LookupError("Work does not exist")
            now = utc_now()
            row = await self._get_interaction(session, account_id, work_id)
            if row is None:
                # Seed unedited side from any existing present relation if this is the first row.
                existing_rel_types: set[str] = set()
                if account_id is not None:
                    existing_rel_types = set(
                        await session.scalars(
                            select(WorkRelation.source_type).where(
                                WorkRelation.account_id == account_id,
                                WorkRelation.work_id == work_id,
                                WorkRelation.source_type.in_(("like", "bookmark")),
                                WorkRelation.state == "present",
                            )
                        )
                    )
                default_other_status = (
                    "upstream_unavailable"
                    if work.availability != "active"
                    else "synced"
                    if account_id is not None and not is_local_work_id(work.aweme_id)
                    else "local_only"
                )
                row = WorkInteraction(
                    account_id=account_id,
                    work_id=work_id,
                    liked=int("like" in existing_rel_types),
                    bookmarked=int("bookmark" in existing_rel_types),
                    liked_sync_status=(
                        default_other_status if "like" in existing_rel_types else "local_only"
                    ),
                    bookmarked_sync_status=(
                        default_other_status if "bookmark" in existing_rel_types else "local_only"
                    ),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            if liked is not None:
                row.liked = int(liked)
                row.liked_updated_at = now
                if liked_sync_status is not None:
                    row.liked_sync_status = liked_sync_status
                    if liked_sync_status == "synced":
                        row.liked_synced_at = now
            if bookmarked is not None:
                row.bookmarked = int(bookmarked)
                row.bookmarked_updated_at = now
                if bookmarked_sync_status is not None:
                    row.bookmarked_sync_status = bookmarked_sync_status
                    if bookmarked_sync_status == "synced":
                        row.bookmarked_synced_at = now
            if clear_last_sync_error:
                row.last_sync_error = None
            elif last_sync_error is not None:
                row.last_sync_error = redact_text(last_sync_error)
            row.updated_at = now
            await session.flush()
            record_change(session, "work", work.id, "upsert", now)
            affected.add(work.id)
        return row

    async def finish_interaction_sync(
        self,
        account_id: int,
        work_id: int,
        *,
        liked_changed: bool = False,
        bookmarked_changed: bool = False,
        liked_value: bool | None = None,
        bookmarked_value: bool | None = None,
        sync_status: str,
        last_sync_error: str | None = None,
        digg_delta: int = 0,
        collect_delta: int = 0,
        other_observed_liked: bool | None = None,
        other_observed_bookmarked: bool | None = None,
    ) -> tuple[Work, WorkInteraction]:
        async with self.archive_transaction() as (session, affected):
            work = await session.get(Work, work_id)
            if work is None:
                raise LookupError("Work does not exist")
            now = utc_now()
            row = await self._get_interaction(session, account_id, work_id)
            if row is None:
                row = WorkInteraction(
                    account_id=account_id,
                    work_id=work_id,
                    liked=int(liked_value is True),
                    bookmarked=int(bookmarked_value is True),
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            if liked_changed:
                if liked_value is not None:
                    row.liked = int(liked_value)
                row.liked_sync_status = sync_status
                if sync_status == "synced":
                    row.liked_synced_at = now
            elif other_observed_liked is not None and work.availability == "active":
                row.liked = int(other_observed_liked)
                row.liked_sync_status = "synced"
                row.liked_synced_at = now
                row.liked_updated_at = row.liked_updated_at or now
            if bookmarked_changed:
                if bookmarked_value is not None:
                    row.bookmarked = int(bookmarked_value)
                row.bookmarked_sync_status = sync_status
                if sync_status == "synced":
                    row.bookmarked_synced_at = now
            elif other_observed_bookmarked is not None and work.availability == "active":
                row.bookmarked = int(other_observed_bookmarked)
                row.bookmarked_sync_status = "synced"
                row.bookmarked_synced_at = now
                row.bookmarked_updated_at = row.bookmarked_updated_at or now

            if sync_status == "sync_failed" and last_sync_error is not None:
                row.last_sync_error = redact_text(last_sync_error)
            elif (
                row.liked_sync_status != "sync_failed"
                and row.bookmarked_sync_status != "sync_failed"
            ):
                row.last_sync_error = None
            row.updated_at = now

            if digg_delta and work.digg_count is not None:
                work.digg_count = max(0, work.digg_count + digg_delta)
                work.updated_at = now
            if collect_delta and work.collect_count is not None:
                work.collect_count = max(0, work.collect_count + collect_delta)
                work.updated_at = now

            if sync_status == "synced":
                for source_type, changed, value in (
                    ("like", liked_changed, bool(row.liked)),
                    ("bookmark", bookmarked_changed, bool(row.bookmarked)),
                ):
                    if not changed:
                        continue
                    rel = await session.scalar(
                        select(WorkRelation).where(
                            WorkRelation.account_id == account_id,
                            WorkRelation.work_id == work_id,
                            WorkRelation.source_type == source_type,
                        )
                    )
                    if rel is not None:
                        if value and rel.state == "removed_from_source":
                            rel.state = "present"
                            rel.removed_at = None
                            rel.last_seen_at = now
                            record_change(session, "work_relation", rel.id, "state_changed", now)
                        elif not value and rel.state == "present":
                            rel.state = "removed_from_source"
                            rel.removed_at = now
                            record_change(session, "work_relation", rel.id, "state_changed", now)

            await session.flush()
            record_change(session, "work", work.id, "upsert", now)
            affected.add(work.id)
        return work, row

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
            layout = self.storage.require_writable_layout()
            cover = await run_file_io(layout.resolve_safe_path, cover_rel_path)
            cover_rel_path = cover.relative_to(layout.root).as_posix()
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

    async def upsert_creator_work(
        self,
        creator_id: int,
        work_id: int,
        *,
        has_remote: bool = True,
        is_pinned: bool = False,
        job_id: int | None = None,
        offset_in_scope: int | None = None,
        backfill: bool = False,
    ) -> CreatorWork:
        async with self.archive_transaction() as (session, affected):
            now = utc_now()
            if not has_remote:
                item = await self.attach_local_creator_work(session, creator_id, work_id, now)
            else:
                filters = (CreatorWork.creator_id == creator_id,)
                item = await session.scalar(select(CreatorWork).where(
                    *filters, CreatorWork.work_id == work_id,
                ))
                if item is None:
                    item = CreatorWork(creator_id=creator_id, work_id=work_id, first_seen_at=now)
                    session.add(item)
                item.has_remote_source = 1
                item.is_pinned = int(is_pinned)
                item.sort_position = await self._sort_position(
                    session, CreatorWork, filters, item.sort_position, job_id, offset_in_scope, backfill,
                )
                changed = item.state == "removed_from_source"
                self._seen(item, now, job_id)
                await session.flush()
                record_change(
                    session, "creator_work", item.id, "state_changed" if changed else "upsert", now,
                )
            affected.add(work_id)
        return item

    @staticmethod
    async def attach_local_creator_work(
        session: AsyncSession, creator_id: int, work_id: int, now: str,
    ) -> CreatorWork:
        item = await session.scalar(select(CreatorWork).where(
            CreatorWork.creator_id == creator_id, CreatorWork.work_id == work_id,
        ))
        if item is None:
            item = CreatorWork(
                creator_id=creator_id, work_id=work_id, has_local_source=1,
                first_seen_at=now, last_seen_at=now,
            )
            session.add(item)
        elif item.has_local_source:
            return item
        else:
            item.has_local_source, item.last_seen_at = 1, now
        await session.flush()
        record_change(session, "creator_work", item.id, "upsert", now)
        return item

    async def reconcile_deep_scan(
        self,
        job_id: int,
        *,
        completed: bool,
        completed_sources: Iterable[str] | None = None,
        catalog_completed: bool = False,
        completed_collection_ids: Iterable[int] | None = None,
        creators_completed: bool = False,
        completed_creator_ids: Iterable[int] | None = None,
        settle_availability: bool = True,
        write_missing_tombstones: bool = False,
    ) -> set[int]:
        """Apply the difference after a complete, non-anomalous scan and return missing work IDs."""
        if not completed:
            return set()
        layout = self.storage.require_writable_layout()
        await self.storage.verify_writable_layout(layout)
        sources = set() if completed_sources is None else set(completed_sources)
        collection_ids = set() if completed_collection_ids is None else set(completed_collection_ids)
        creator_ids = set(completed_creator_ids or ())
        async with (
            self._report_reconcile_storage_errors(layout),
            self.archive_transaction(layout=layout) as (session, affected),
        ):
            job = await session.get(SyncJob, job_id)
            if job is None:
                raise LookupError("Sync job does not exist")
            if job.mode != "deep" or job.status not in {"running", "succeeded"} or job.error_code:
                return set()
            if job.scope == "all" and settle_availability:
                account = await session.get(Account, job.account_id)
                required = set(json.loads(account.sync_scopes_json))
                completed_scopes = sources.copy()
                if catalog_completed:
                    completed_scopes.add("collections")
                if creators_completed:
                    completed_scopes.add("creators")
                if required - completed_scopes:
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
                if "creators" in required:
                    eligible = select(Creator.id).where(
                        Creator.account_id == job.account_id, Creator.state == "active",
                        Creator.sync_enabled == 1, Creator.sec_uid.is_not(None),
                        Creator.created_at <= (job.started_at or job.created_at),
                    )
                    if set(await session.scalars(eligible)) - creator_ids:
                        settle_availability = False
            elif job.scope in {"like", "bookmark"}:
                if completed_sources is not None and not sources:
                    return set()
                if catalog_completed or collection_ids or creators_completed or creator_ids or sources - {job.scope}:
                    raise ValueError("Scan dimensions must belong to the sync job")
                sources.add(job.scope)
            elif job.scope == "collections":
                if sources or creators_completed or creator_ids:
                    raise ValueError("Collection sync cannot settle other dimensions")
            elif job.scope == "single_collection":
                if completed_collection_ids is not None and not collection_ids:
                    return set()
                target = int(job.target_ref)
                if sources or catalog_completed or creators_completed or creator_ids or collection_ids - {target}:
                    raise ValueError("Scan dimensions must belong to the selected collection")
                collection_ids.add(target)
            elif job.scope in {"creators", "single_creator"}:
                if sources or catalog_completed or collection_ids:
                    raise ValueError("Creator sync cannot settle other dimensions")
                if job.scope == "single_creator" and creator_ids - {int(job.target_ref)}:
                    raise ValueError("Scan dimensions must belong to the selected creator")
            elif job.scope != "all":
                return set()
            if sources - {"like", "bookmark"}:
                raise ValueError("Only list sources can be reconciled")
            if not (sources or catalog_completed or collection_ids or creator_ids):
                return set()
            now = utc_now()
            removed_interactions = await self._reconcile_relations(
                session,
                affected,
                job,
                sources,
                catalog_completed,
                collection_ids,
                creator_ids,
                now,
            )
            if not settle_availability:
                return set()
            previously_removed = None
            if job.scope in {"all", "creators", "single_creator"} and write_missing_tombstones:
                # An earlier run may have reconciled healthy dimensions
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
                    select(CreatorWork.id).join(Creator).where(
                        CreatorWork.work_id == Work.id, Creator.account_id == job.account_id,
                        Creator.id.in_(creator_ids), Creator.state == "active",
                        Creator.sec_uid.is_not(None), CreatorWork.has_remote_source == 1,
                        CreatorWork.state == "removed_from_source",
                    ).exists(),
                )
            missing = await self._settle_missing(
                session, affected, now, previously_removed=previously_removed,
                layout=layout if write_missing_tombstones else None,
            )
            await self._reconcile_interactions(session, affected, removed_interactions, now)
            return missing

    @asynccontextmanager
    async def _report_reconcile_storage_errors(self, layout: LibraryLayout) -> AsyncIterator[None]:
        try:
            yield
        except OSError as exc:
            await self.storage.report_io_error(exc, root=layout.root)
            if not self.storage.is_writable:
                self.storage.require_writable_layout()
            raise

    @staticmethod
    async def _reconcile_relations(
        session: AsyncSession,
        affected: set[int],
        job: SyncJob,
        sources: set[str],
        catalog_completed: bool,
        collection_ids: set[int],
        creator_ids: set[int],
        now: str,
    ) -> list[tuple[int, int, str]]:
        removed_interactions: list[tuple[int, int, str]] = []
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
            (
                CreatorWork,
                "creator_work",
                (
                    CreatorWork.has_remote_source == 1,
                    CreatorWork.creator_id.in_(select(Creator.id).where(
                        Creator.account_id == job.account_id, Creator.id.in_(creator_ids),
                        Creator.state == "active", Creator.sec_uid.is_not(None),
                    )),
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
                if isinstance(row, CreatorWork):
                    row.is_pinned = 0
                elif (
                    isinstance(row, WorkRelation)
                    and row.account_id is not None
                    and row.source_type in {"like", "bookmark"}
                ):
                    removed_interactions.append((row.account_id, row.work_id, row.source_type))
                affected.add(row.work_id)
                record_change(session, entity, row.id, "state_changed", now)
        return removed_interactions

    @classmethod
    async def _reconcile_interactions(
        cls,
        session: AsyncSession,
        affected: set[int],
        removed_interactions: list[tuple[int, int, str]],
        now: str,
    ) -> None:
        for account_id, work_id, source_type in removed_interactions:
            work = await session.get(Work, work_id)
            if work is None:
                continue
            await cls._apply_upstream_interaction(
                session,
                account_id,
                work,
                now,
                liked=False if source_type == "like" else None,
                bookmarked=False if source_type == "bookmark" else None,
            )
            affected.add(work_id)

    async def _settle_missing(
        self,
        session: AsyncSession,
        affected: set[int],
        now: str,
        *,
        previously_removed=None,
        layout: LibraryLayout | None = None,
    ) -> set[int]:
        if not affected and previously_removed is None:
            return set()
        direct = select(WorkRelation.id).where(
            WorkRelation.work_id == Work.id,
            WorkRelation.source_type.in_(("like", "bookmark")),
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
        remote_creator = select(CreatorWork.id).join(Creator).where(
            CreatorWork.work_id == Work.id, CreatorWork.has_remote_source == 1,
            Creator.state == "active",
        )
        candidates = Work.id.in_(affected)
        if previously_removed is not None:
            candidates = or_(candidates, previously_removed)
        rows = (
            await session.scalars(
                select(Work).where(
                    candidates,
                    Work.availability == "active",
                    or_(direct.exists(), any_collection.exists(), remote_creator.exists()),
                    ~direct.where(WorkRelation.state == "present").exists(),
                    ~present_collection.exists(),
                    ~remote_creator.where(CreatorWork.state == "present").exists(),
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
            if layout is not None:
                self._writable_layout(layout)

                def write_missing() -> None:
                    directory = layout.work_dir(work.storage_rel_dir, aweme_id=work.aweme_id)
                    tombstone = layout.work_file(directory / "raw_tombstone.json")
                    if not tombstone.is_file():
                        write_raw_tombstone(directory, {
                            "aweme_id": work.aweme_id, "availability": "missing_from_source",
                            "disappeared_at": now,
                        })

                await run_file_io(write_missing)
        await clear_work_retries(session, [work.id for work in rows])
        return {work.id for work in rows}

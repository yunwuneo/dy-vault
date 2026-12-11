from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import ExitStack, suppress
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Any, Literal

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app.api.errors import AppError
from app.api.v1.common import not_found, page_rows
from app.collectors.identifiers import clean_creator_display_name, normalize_creator_nickname
from app.config import Settings
from app.db.models import (
    Account,
    Creator,
    CreatorWork,
    ImportBatch,
    ImportItem,
    ImportStagingFile,
    MediaAsset,
    Work,
    format_utc,
    utc_now,
)
from app.importers.committer import prepare_work
from app.importers.creator_matcher import STRIPPED_UPLOAD_ROOT, CreatorIndex, upload_root_to_strip
from app.importers.grouper import group_files
from app.importers.models import ScanResult, SourceError
from app.importers.planner import (
    IMPORTABLE,
    UNSELECTABLE,
    effective_metadata,
    make_item,
    normalize_overrides,
    refresh_detected_creator,
    replan,
    valid_override_id,
)
from app.importers.sniff import MIB, SUPPORTED_EXTENSIONS
from app.importers.sources import (
    DirectorySourceReader,
    StagingSourceReader,
    cleanup_staging,
    remove_staging_batch,
    validate_relative_path,
)
from app.importers.upload_stream import MAX_CHUNK_FILES, UploadStream
from app.repositories.works_repo import WorksRepository, record_change
from app.security.redaction import redact_text
from app.services.account_service import AccountService, account_by_id
from app.services.downloader import download_payload
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.services.runtime_settings import SettingsStore
from app.storage.atomic import run_file_io
from app.storage.disk_space import DiskSpaceLowError, check_disk_space
from app.storage.layout import LibraryLayout
from app.storage.manager import StorageUnavailableError, StorageWriteFrozenError

logger = logging.getLogger(__name__)

_ACTIVE = ("scanning", "queued", "running")
_STAGED = ("uploading", "scanning", "preview_ready", "queued", "running")
_END = ("succeeded", "partial_succeeded", "failed", "canceled", "expired")
_MATCH_COUNTERS = {
    "new": "items_new",
    "merge_missing": "items_merge",
    "duplicate_skip": "items_duplicate",
    "conflict": "items_conflict",
    "error": "items_error",
}
_COMMIT_COUNTERS = {
    "imported": "items_imported",
    "merged": "items_merged",
    "skipped": "items_skipped",
    "failed": "items_failed",
}
_COMMITTED_CREATOR = func.json_extract(ImportItem.diff_json, "$.committed_creator_id")
_PROGRESS = frozenset(
    {
        "scanned_entries",
        "scanned_files",
        "ignored_files",
        "current_stage",
        "current_label",
        "items_processed",
        "items_imported",
        "items_merged",
        "items_skipped",
        "items_failed",
        "bytes_copied",
    }
)


def _future(**delta) -> str:
    return format_utc(datetime.now(UTC) + timedelta(**delta))


def _state_error(message: str, code: str = "IMPORT_BATCH_STATE") -> AppError:
    return AppError(409, code, message)


def batch_payload(batch: ImportBatch, progress: dict | None = None) -> dict:
    excluded = {"staging_rel_dir", "warnings_json"}
    payload = {
        column.name: getattr(batch, column.name)
        for column in ImportBatch.__table__.columns
        if column.name not in excluded
    }
    payload.update({key: value for key, value in (progress or {}).items() if key in _PROGRESS})
    payload["recursive"] = bool(payload["recursive"])
    payload["preview_truncated"] = bool(payload["preview_truncated"])
    strip_root = payload["strip_upload_root"]
    payload["strip_upload_root"] = None if strip_root is None else bool(strip_root)
    payload.update(
        target_account_label=None,
        items_unassigned_creator=0,
        creator_groups_count=0,
        committed_creators=[],
    )
    payload["warnings"] = json.loads(batch.warnings_json)
    return payload


def item_payload(item: ImportItem, creator: Creator | None = None) -> dict:
    payload = {
        column.name: getattr(item, column.name)
        for column in ImportItem.__table__.columns
        if not column.name.endswith("_json")
    }
    payload["is_local_id"] = bool(item.is_local_id)
    payload["selected"] = bool(item.selected)
    data = json.loads(item.parsed_metadata_json)
    payload["parsed_metadata"] = data["fields"]
    payload["metadata_only"] = data["metadata_only"]
    payload["overrides"] = json.loads(item.overrides_json or "null")
    payload["diff"] = json.loads(item.diff_json)
    payload["warnings"] = json.loads(item.warnings_json)
    payload["has_creator_override"] = item.creator_override_json is not None
    payload["target_creator_nickname"] = creator.nickname if creator else None
    fields = ("rel_path", "role", "sort_order", "extension", "mime_type")
    payload["files"] = [
        {**{name: file[name] for name in fields}, "file_size_bytes": file["size"]}
        for file in json.loads(item.files_json)
    ]
    return payload


def _filtered_items(
    batch_id: int,
    *,
    match_status=None,
    commit_status=None,
    detected_format=None,
    selected=None,
    edited_only=None,
    q=None,
    item_ids=None,
    creator_group_key=None,
    creator_action=None,
):
    statement = select(ImportItem).where(ImportItem.batch_id == batch_id)
    if match_status:
        matches = {"importable": IMPORTABLE, "issue": UNSELECTABLE}.get(
            match_status, (match_status,)
        )
        statement = statement.where(ImportItem.match_status.in_(matches))
    for column, value in (
        (ImportItem.commit_status, commit_status),
        (ImportItem.detected_format, detected_format),
        (ImportItem.selected, selected),
        (ImportItem.creator_group_key, creator_group_key),
        (ImportItem.creator_action, creator_action),
    ):
        if value is not None:
            statement = statement.where(column == value)
    if edited_only:
        statement = statement.where(
            or_(
                ImportItem.overrides_json.is_not(None),
                ImportItem.creator_override_json.is_not(None),
            )
        )
    if q and q.strip():
        statement = statement.where(
            or_(
                *(
                    column.icontains(q.strip(), autoescape=True)
                    for column in (
                        ImportItem.display_title,
                        ImportItem.author_nickname,
                        ImportItem.effective_aweme_id,
                        ImportItem.group_key,
                    )
                )
            )
        )
    if item_ids is not None:
        statement = statement.where(ImportItem.id.in_(item_ids))
    return statement


class ImportService:
    def __init__(
        self,
        works: WorksRepository,
        settings: Settings,
        runtime: SettingsStore,
        bus: EventBus,
        notifier: Notifier,
    ):
        self.works = works
        self.db = works.db
        self.storage = works.storage
        self.settings = settings
        self.runtime = runtime
        self.bus = bus
        self.notifier = notifier
        self.creator_meta_refresh: Callable[[int], Awaitable[None]] | None = None
        self.directory = DirectorySourceReader(settings.import_dir) if settings.import_dir else None
        self._control = asyncio.Lock()
        self._upload_lock = asyncio.Lock()
        self._uploading: set[int] = set()
        self._upload_canceled: set[int] = set()
        self._cancels: dict[int, Event] = {}
        self._jobs: dict[int, asyncio.Task] = {}
        self._janitor: asyncio.Task | None = None

    def _publish(self, batch: ImportBatch, payload: dict | None = None) -> None:
        self.bus.publish("import.updated", payload if payload is not None else batch_payload(batch))

    @property
    def layout(self) -> LibraryLayout:
        return self.storage.layout

    async def _check_space(self, layout: LibraryLayout, extra_bytes: int = 0) -> None:
        await check_disk_space(
            layout.root,
            self.db.db_path.parent,
            self.runtime.current.min_free_disk_mb,
            extra_bytes=extra_bytes,
        )

    @property
    def control_lock(self) -> asyncio.Lock:
        return self._control

    def has_active_work(self) -> bool:
        return bool(self._uploading or self._jobs)

    async def inspect_storage_blockers(self, session) -> tuple[int, list[int]]:
        active_ids = set(
            await session.scalars(
                select(ImportBatch.id).where(ImportBatch.status.in_((*_ACTIVE, "uploading")))
            )
        )
        staged_ids = list(
            await session.scalars(
                select(ImportBatch.id)
                .where(
                    ImportBatch.mode == "upload",
                    ImportBatch.status == "preview_ready",
                )
                .order_by(ImportBatch.id)
            )
        )
        return len(active_ids | self._uploading | self._jobs.keys()), staged_ids

    async def discard_staged_uploads(self, layout: LibraryLayout, batch_ids: list[int]) -> None:
        async with self._control:
            await self.discard_staged_uploads_locked(layout, batch_ids)

    async def discard_staged_uploads_locked(
        self, layout: LibraryLayout | None, batch_ids: list[int]
    ) -> None:
        # Keep the old preview blocked if its staging files cannot be removed.
        for batch_id in batch_ids:
            if layout is not None:
                with suppress(FileNotFoundError):
                    await run_file_io(remove_staging_batch, layout, batch_id)
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                self._require_status(batch, "preview_ready")
                self._finish_row(batch, "canceled")
                await session.execute(
                    delete(ImportStagingFile).where(ImportStagingFile.batch_id == batch_id)
                )
            self._publish(batch)

    async def expire_directory_previews(self, session) -> list[ImportBatch]:
        batches = list(
            await session.scalars(
                select(ImportBatch).where(
                    ImportBatch.mode == "directory",
                    ImportBatch.status == "preview_ready",
                )
            )
        )
        for batch in batches:
            self._finish_row(batch, "expired", "IMPORT_EXPIRED", "Archive storage changed")
        return batches

    def publish_storage_expirations(self, batches: list[ImportBatch]) -> None:
        for batch in batches:
            self._publish(batch)

    async def start(self) -> None:
        recovered = []
        async with self.db.write_transaction() as session:
            for batch in await session.scalars(
                select(ImportBatch).where(ImportBatch.status.in_((*_ACTIVE, "uploading")))
            ):
                await session.execute(
                    update(ImportItem)
                    .where(
                        ImportItem.batch_id == batch.id,
                        ImportItem.selected == 1,
                        ImportItem.commit_status.in_(("pending", "running")),
                    )
                    .values(commit_status="canceled", updated_at=utc_now())
                )
                status = (
                    "partial_succeeded" if batch.items_imported + batch.items_merged else "failed"
                )
                self._finish_row(
                    batch, status, "IMPORT_INTERRUPTED", "Import was interrupted by restart"
                )
                recovered.append(batch)
        for batch in recovered:
            await self._notify_failure(batch)
        if self._janitor is None:
            self._janitor = asyncio.create_task(self._expire_periodically())

    async def ensure_staging_ready(self) -> None:
        async with self._control:
            layout = self.storage.require_writable_layout()
            await self.storage.verify_writable_layout(layout)
            await run_file_io(
                lambda: layout.import_tmp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            )
            await self._expire(sweep=True, layout=layout)

    async def close(self) -> None:
        for cancel in self._cancels.values():
            cancel.set()
        tasks = list(self._jobs.values())
        if self._janitor:
            tasks.append(self._janitor)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def config(self) -> dict:
        enabled = self.directory is not None and await run_file_io(lambda: self.directory.enabled)
        return {
            "directory_scan_enabled": enabled,
            "scan_root_display": "/import" if enabled else None,
            "max_upload_file_mb": self.runtime.current.max_video_size_mb,
            "max_upload_batch_mb": self.settings.import_max_upload_mb,
            "max_upload_files": self.settings.import_max_upload_files,
            "max_upload_chunk_files": MAX_CHUNK_FILES,
            "scan_max_files": self.settings.import_scan_max_files,
            "preview_ttl_hours": self.settings.import_preview_ttl_hours,
            "supported_extensions": SUPPORTED_EXTENSIONS,
        }

    def _directory_reader(self) -> DirectorySourceReader:
        if self.directory is None:
            raise AppError(404, "DIRECTORY_IMPORT_DISABLED", "Directory import is disabled")
        return self.directory

    @staticmethod
    def _subpath(subpath: str) -> str:
        try:
            return validate_relative_path(subpath, allow_root=True)
        except ValueError:
            raise AppError(
                422, "INVALID_SOURCE_PATH", "Invalid relative import directory"
            ) from None

    async def directories(self, subpath: str) -> dict:
        subpath = self._subpath(subpath)
        try:
            entries, direct_file_count = await run_file_io(self._directory_reader().browse, subpath)
        except SourceError as exc:
            raise AppError(404, exc.code, str(exc)) from None
        return {
            "subpath": subpath,
            "parent_subpath": subpath.rpartition("/")[0] if subpath else None,
            "entries": entries,
            "direct_file_count": direct_file_count,
        }

    @staticmethod
    async def _batch(session, batch_id: int) -> ImportBatch:
        batch = await session.get(ImportBatch, batch_id)
        if not batch:
            raise not_found("Import batch not found")
        return batch

    @staticmethod
    async def _creator_account(session, batch: ImportBatch) -> Account | None:
        if batch.target_mode != "creator":
            return None
        with session.no_autoflush:
            account = account_by_id(await session.get(Account, batch.target_account_id))
        AccountService.require_unarchived(account)
        return account

    @staticmethod
    async def _creator_index(session, account_id: int) -> CreatorIndex:
        return CreatorIndex(
            await session.scalars(
                select(Creator)
                .where(Creator.account_id == account_id, Creator.platform == "douyin")
                .order_by(Creator.id)
            )
        )

    @staticmethod
    async def _validate_creator_defaults(session, batch: ImportBatch) -> None:
        if batch.default_creator_id is not None:
            with session.no_autoflush:
                creator = await session.get(Creator, batch.default_creator_id)
            if (
                creator is None
                or creator.account_id != batch.target_account_id
                or creator.platform != "douyin"
            ):
                raise not_found("Creator not found")
            if creator.state == "merged":
                raise _state_error("Creator has been merged", "CREATOR_ALREADY_MERGED")

    @staticmethod
    def _creator_name(value: str) -> str:
        name = clean_creator_display_name(value)
        if name is None or not normalize_creator_nickname(name):
            raise AppError(422, "VALIDATION_ERROR", "A creator nickname is required")
        return name

    @classmethod
    def _apply_creator_config(cls, batch: ImportBatch, changes: dict) -> None:
        strategy = changes.get("creator_strategy") or batch.creator_strategy or "auto_dir"
        default_id = batch.default_creator_id if strategy == "single_creator" else None
        default_name = batch.default_creator_name if strategy == "single_creator" else None
        if "default_creator_id" in changes:
            default_id = changes["default_creator_id"]
            if default_id is not None:
                default_name = None
        if "default_creator_name" in changes:
            default_name = changes["default_creator_name"]
            if default_name is not None and "default_creator_id" not in changes:
                default_id = None
        if (
            default_id is not None
            and default_name is not None
            or strategy != "single_creator"
            and (default_id is not None or default_name is not None)
        ):
            raise AppError(
                422, "VALIDATION_ERROR", "Choose one default for the single creator strategy"
            )
        strip_root = changes.get(
            "strip_upload_root", batch.strip_upload_root if strategy == "auto_dir" else None
        )
        if strip_root is not None and (batch.mode != "upload" or strategy != "auto_dir"):
            raise AppError(
                422, "VALIDATION_ERROR", "Only automatic creator uploads can strip a wrapper folder"
            )
        batch.creator_strategy = strategy
        batch.default_creator_id = default_id
        batch.default_creator_name = (
            cls._creator_name(default_name) if default_name is not None else None
        )
        batch.strip_upload_root = int(strip_root) if strip_root is not None else None

    async def _configure_batch(self, session, batch: ImportBatch, **options) -> None:
        batch.target_mode = options.pop("target_mode", batch.target_mode or "library")
        if batch.target_mode == "library":
            if any(value is not None for value in options.values()):
                raise AppError(422, "VALIDATION_ERROR", "Creator options require a creator import")
            batch.target_account_id = batch.creator_strategy = None
            batch.default_creator_id = batch.default_creator_name = batch.strip_upload_root = None
            return
        batch.target_account_id = options.pop("target_account_id", batch.target_account_id)
        if batch.target_account_id is None:
            raise AppError(422, "VALIDATION_ERROR", "A target account is required")
        self._apply_creator_config(batch, options)
        await self._creator_account(session, batch)
        await self._validate_creator_defaults(session, batch)

    async def _batch_views(self, session, batches: list[ImportBatch]) -> dict[int, dict]:
        payloads = {batch.id: batch_payload(batch) for batch in batches}
        account_ids = {batch.target_account_id for batch in batches if batch.target_account_id}
        if not account_ids:
            return payloads
        labels = dict(
            (
                await session.execute(
                    select(Account.id, Account.label).where(Account.id.in_(account_ids))
                )
            ).all()
        )
        creator_batches = {batch.id: batch for batch in batches if batch.target_mode == "creator"}
        counts = (
            await session.execute(
                select(
                    ImportItem.batch_id,
                    func.count().filter(ImportItem.creator_action == "unassigned"),
                    func.count(func.distinct(ImportItem.creator_group_key)),
                )
                .where(ImportItem.batch_id.in_(creator_batches))
                .group_by(ImportItem.batch_id)
            )
        ).all()
        for batch_id, unassigned, groups in counts:
            payloads[batch_id].update(
                items_unassigned_creator=unassigned, creator_groups_count=groups
            )
        for batch in creator_batches.values():
            payloads[batch.id]["target_account_label"] = labels.get(batch.target_account_id)
        finished = [
            batch.id
            for batch in creator_batches.values()
            if batch.status in _END and batch.items_processed
        ]
        if finished:
            committed = (
                await session.execute(
                    select(ImportItem.batch_id, _COMMITTED_CREATOR, ImportItem.committed_work_id)
                    .where(
                        ImportItem.batch_id.in_(finished),
                        _COMMITTED_CREATOR.is_not(None),
                        ImportItem.committed_work_id.is_not(None),
                    )
                    .distinct()
                    .order_by(ImportItem.batch_id, _COMMITTED_CREATOR)
                )
            ).all()
            indexes = {}
            summaries = {}
            for batch_id, creator_id, work_id in committed:
                account_id = creator_batches[batch_id].target_account_id
                if account_id not in indexes:
                    indexes[account_id] = await self._creator_index(session, account_id)
                creator = indexes[account_id].follow(creator_id)
                if creator:
                    _, works = summaries.setdefault((batch_id, creator.id), (creator, set()))
                    works.add(work_id)
            for (batch_id, _), (creator, works) in summaries.items():
                is_local = creator.sec_uid is None
                payloads[batch_id]["committed_creators"].append(
                    {
                        "id": creator.id,
                        "nickname": creator.nickname,
                        "kind": "local" if is_local else "online",
                        "state": creator.state,
                        "is_local": is_local,
                        "works_attached": len(works),
                    }
                )
        return payloads

    async def get_batch(self, batch_id: int) -> dict:
        async with self.db.read_session() as session:
            batch = await self._batch(session, batch_id)
            payload = (await self._batch_views(session, [batch]))[batch_id]
        live = self.bus.live_import_progress.get(batch_id) if batch.status in _ACTIVE else None
        payload.update({key: value for key, value in (live or {}).items() if key in _PROGRESS})
        return payload

    async def list_batches(self, *, page: int, page_size: int, mode=None, status=None) -> dict:
        statement = select(ImportBatch).order_by(ImportBatch.id.desc())
        if mode:
            statement = statement.where(ImportBatch.mode == mode)
        if status:
            statement = statement.where(ImportBatch.status == status)
        async with self.db.read_session() as session:
            rows, total = await page_rows(session, statement, page, page_size)
            payloads = await self._batch_views(session, rows)
        return {
            "items": list(payloads.values()),
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def list_items(self, batch_id: int, *, page: int, page_size: int, **filters) -> dict:
        async with self.db.read_session() as session:
            await self._batch(session, batch_id)
            statement = _filtered_items(batch_id, **filters).order_by(ImportItem.id)
            statement = statement.add_columns(Creator).outerjoin(
                Creator, Creator.id == ImportItem.target_creator_id
            )
            rows, total = await page_rows(session, statement, page, page_size, scalars=False)
        return {
            "items": [item_payload(item, creator) for item, creator in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def list_creator_groups(self, batch_id: int, page: int, page_size: int) -> dict:
        key, action = ImportItem.creator_group_key, ImportItem.creator_action
        group_counts = (
            select(
                key,
                action,
                ImportItem.target_creator_id,
                func.min(ImportItem.target_creator_name).label("target_creator_name"),
                func.count().label("items_total"),
                *(
                    func.count().filter(ImportItem.match_status == status).label(label)
                    for status, label in _MATCH_COUNTERS.items()
                ),
                func.count().filter(ImportItem.selected == 1).label("items_selected"),
                func.count()
                .filter(ImportItem.selected == 1, ImportItem.match_status.in_(IMPORTABLE))
                .label("items_selected_importable"),
                func.count()
                .filter(
                    ImportItem.match_status == "duplicate_skip",
                    func.json_extract(ImportItem.diff_json, "$.will_attach_creator") == 1,
                )
                .label("items_attachable_duplicate"),
            )
            .where(ImportItem.batch_id == batch_id, key.is_not(None))
            .group_by(key, action, ImportItem.target_creator_id)
            .subquery()
        )
        columns = group_counts.c
        statement = (
            select(
                *columns,
                Creator.nickname.label("target_creator_nickname"),
                Creator.state.label("target_creator_state"),
                case((Creator.id.is_not(None), Creator.sec_uid.is_(None))).label(
                    "target_creator_is_local"
                ),
            )
            .outerjoin(Creator, Creator.id == columns.target_creator_id)
            .order_by(
                case(
                    {"unassigned": 0, "create_local": 1, "match_existing": 2},
                    value=columns.creator_action,
                ),
                columns.creator_group_key,
            )
        )
        async with self.db.read_session() as session:
            await self._batch(session, batch_id)
            rows, total = await page_rows(session, statement, page, page_size, scalars=False)
            items = {
                row.creator_group_key: dict(row._mapping, detected_sec_uids=[]) for row in rows
            }
            if items:
                uid = ImportItem.detected_creator_sec_uid
                distinct_uids = (
                    select(
                        key.label("key"),
                        uid.label("uid"),
                        func.min(ImportItem.id).label("first_id"),
                    )
                    .where(ImportItem.batch_id == batch_id, key.in_(items), uid.is_not(None))
                    .group_by(key, uid)
                    .subquery()
                )
                ranked = select(
                    distinct_uids.c.key,
                    distinct_uids.c.uid,
                    func.row_number()
                    .over(partition_by=distinct_uids.c.key, order_by=distinct_uids.c.first_id)
                    .label("rank"),
                ).subquery()
                for group_key, uid in (
                    await session.execute(
                        select(ranked.c.key, ranked.c.uid)
                        .where(ranked.c.rank <= 5)
                        .order_by(ranked.c.key, ranked.c.rank)
                    )
                ).all():
                    items[group_key]["detected_sec_uids"].append(uid)
        return {"items": list(items.values()), "total": total, "page": page, "page_size": page_size}

    async def _expire_periodically(self) -> None:
        while True:
            await asyncio.sleep(600)
            try:
                async with self._control:
                    if self.storage.is_writable:
                        await self._expire()
            except Exception as exc:
                logger.warning("Import staging cleanup failed (%s)", type(exc).__name__)

    async def _expire(
        self,
        *,
        sweep: bool = False,
        layout: LibraryLayout | None = None,
    ) -> None:
        layout = layout or (self.layout if self.storage.is_writable else None)
        expired = []
        async with self.db.write_transaction() as session:
            expiring = select(ImportBatch).where(
                ImportBatch.status.in_(("uploading", "preview_ready")),
                ImportBatch.expires_at <= utc_now(),
            )
            if self._uploading:
                expiring = expiring.where(ImportBatch.id.not_in(self._uploading))
            for batch in await session.scalars(expiring):
                self._finish_row(
                    batch, "expired", "IMPORT_EXPIRED", "Import preview or upload expired"
                )
                expired.append(batch)
            keep = (
                set(
                    await session.scalars(
                        select(ImportBatch.id).where(
                            ImportBatch.mode == "upload",
                            ImportBatch.status.in_(_STAGED),
                        )
                    )
                )
                | self._uploading
                | self._jobs.keys()
            )
            kept: dict[int, set[str]] = {batch_id: set() for batch_id in keep}
            if sweep:
                for batch_id, name in await session.execute(
                    select(ImportStagingFile.batch_id, ImportStagingFile.blob_name)
                ):
                    if batch_id in kept:
                        kept[batch_id].add(name)
            active_files = select(ImportBatch.id).where(ImportBatch.status.in_(_STAGED))
            removable = delete(ImportStagingFile).where(
                ImportStagingFile.batch_id.not_in(active_files)
            )
            if self._uploading:
                removable = removable.where(ImportStagingFile.batch_id.not_in(self._uploading))
            await session.execute(removable)
        if layout is not None and self.storage.is_writable and layout == self.layout:
            try:
                await self.storage.verify_writable_layout(layout)
                await run_file_io(cleanup_staging, layout, kept, sweep=sweep)
            except (StorageUnavailableError, StorageWriteFrozenError):
                pass
            except OSError as exc:
                await self.storage.report_io_error(exc, root=layout.root)
                raise
        for batch in expired:
            self._publish(batch)

    async def create_upload(self, note: str | None, **creator_options) -> dict:
        async with self._control:
            layout = self.storage.require_writable_layout()
            await self._expire(layout=layout)
            self.storage.require_writable_layout()
            async with self.db.write_transaction() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(ImportBatch)
                    .where(ImportBatch.status == "uploading")
                )
                if count >= 5:
                    raise _state_error(
                        "At most five upload batches can be active", "IMPORT_UPLOAD_BUSY"
                    )
                batch = ImportBatch(
                    mode="upload",
                    status="uploading",
                    note=redact_text(note) if note else None,
                    expires_at=_future(hours=1),
                )
                await self._configure_batch(session, batch, **creator_options)
                session.add(batch)
                await session.flush()
                batch.staging_rel_dir = f".tmp/imports/{batch.id}"
                payload = (await self._batch_views(session, [batch]))[batch.id]
        self._publish(batch, payload)
        return payload

    async def upload(self, batch_id: int, request: Request) -> dict:
        async with self._upload_lock:
            layout = self.storage.require_writable_layout()
            try:
                async with self._control:
                    layout = self.storage.require_writable_layout()
                    await self._expire(layout=layout)
                    self.storage.require_writable_layout()
                    async with self.db.read_session() as session:
                        batch = await self._batch(session, batch_id)
                        self._require_status(batch, "uploading")
                        site_used = await session.scalar(
                            select(
                                func.coalesce(
                                    func.sum(ImportStagingFile.file_size_bytes),
                                    0,
                                )
                            )
                        )
                    self._uploading.add(batch_id)
                return await self._upload_stream(layout, batch, site_used, request)
            except OSError as exc:
                await self.storage.report_io_error(exc, root=layout.root)
                if not self.storage.is_writable:
                    self.storage.require_writable_layout()
                raise
            finally:
                if batch_id in self._uploading:
                    async with self._control:
                        self._uploading.discard(batch_id)
                        self._upload_canceled.discard(batch_id)
                        async with self.db.read_session() as session:
                            latest = await session.get(ImportBatch, batch_id)
                        if latest is not None and latest.status in _END:
                            await self._cleanup_finished(latest, layout=layout)

    async def _upload_stream(
        self,
        layout: LibraryLayout,
        batch: ImportBatch,
        site_used: int,
        request: Request,
    ) -> dict:
        reader = StagingSourceReader(layout, batch.id)
        limits = (
            self.settings.import_max_upload_files - batch.uploaded_files,
            self.settings.import_max_upload_mb * MIB - batch.uploaded_bytes,
            8192 * MIB - site_used,
        )
        if min(limits) <= 0:
            raise AppError(413, "IMPORT_UPLOAD_LIMIT", "No upload staging quota remains")
        stack = ExitStack()
        try:
            await self.storage.verify_writable_layout(layout)
            fd = await run_file_io(stack.enter_context, reader.open_staging(create=True))
            stream = UploadStream(
                fd,
                sequence=batch.uploaded_files,
                file_limit=limits[0],
                byte_limit=limits[1],
                site_byte_limit=limits[2],
                max_file_bytes=self.runtime.current.max_video_size_mb * MIB,
            )
            # A canceled request may arrive while a staging fsync or DB commit is in progress.
            persisted = False
            try:
                rows = await stream.consume(
                    request,
                    lambda extra_bytes: self._check_space(layout, extra_bytes),
                    lambda: batch.id in self._upload_canceled,
                )

                async def persist() -> ImportBatch:
                    nonlocal persisted
                    async with self.db.write_transaction() as session:
                        current = await self._batch(session, batch.id)
                        self._require_status(current, "uploading")
                        for row in rows:
                            session.add(
                                ImportStagingFile(
                                    batch_id=batch.id,
                                    blob_name=row.blob_name,
                                    rel_path=row.rel_path,
                                    file_size_bytes=row.file_size_bytes,
                                    last_modified_ms=row.last_modified_ms,
                                )
                            )
                        current.uploaded_files += len(rows)
                        current.uploaded_bytes += stream.bytes_written
                        current.expires_at = _future(hours=1)
                        current.updated_at = utc_now()
                    persisted = True
                    return current

                task = asyncio.create_task(persist())
                try:
                    batch = await asyncio.shield(task)
                except asyncio.CancelledError:
                    await asyncio.gather(task, return_exceptions=True)
                    raise
            except IntegrityError:
                raise _state_error(
                    "Relative file path already uploaded", "DUPLICATE_RELATIVE_PATH"
                ) from None
            finally:
                if not persisted:
                    await run_file_io(stream.discard)
        finally:
            await run_file_io(stack.close)
        self._publish(batch)
        return {
            "batch_id": batch.id,
            "accepted_count": len(rows),
            "uploaded_files": batch.uploaded_files,
            "uploaded_bytes": batch.uploaded_bytes,
        }

    @staticmethod
    def _require_status(batch: ImportBatch, *statuses: str) -> None:
        if batch.status not in statuses:
            raise _state_error("Import batch is in a different state")
        if batch.expires_at and batch.expires_at <= utc_now():
            raise _state_error("Import batch has expired", "IMPORT_EXPIRED")

    def _launch(self, batch_id: int, job: Coroutine[Any, Any, None]) -> None:
        self._cancels.setdefault(batch_id, Event())
        task = asyncio.create_task(job)
        self._jobs[batch_id] = task
        task.add_done_callback(lambda finished: self._job_done(batch_id, finished))

    def _job_done(self, batch_id: int, task: asyncio.Task) -> None:
        if self._jobs.get(batch_id) is task:
            self._jobs.pop(batch_id, None)
            self._cancels.pop(batch_id, None)
        if not task.cancelled() and (error := task.exception()):
            logger.error("Import batch %s worker failed (%s)", batch_id, type(error).__name__)

    async def start_scan(
        self, subpath: str, recursive: bool, note: str | None, **creator_options
    ) -> dict:
        subpath = self._subpath(subpath)
        reader = self._directory_reader()
        try:
            await run_file_io(reader.validate_directory, subpath)
        except SourceError as exc:
            raise AppError(404, exc.code, str(exc)) from None
        async with self._control:
            layout = self.storage.require_writable_layout()
            try:
                async with self.db.write_transaction() as session:
                    batch = ImportBatch(
                        mode="directory",
                        status="scanning",
                        source_subpath=subpath,
                        recursive=int(recursive),
                        note=redact_text(note) if note else None,
                        started_at=utc_now(),
                        current_stage="scanning",
                    )
                    await self._configure_batch(session, batch, **creator_options)
                    session.add(batch)
                    await session.flush()
                    payload = (await self._batch_views(session, [batch]))[batch.id]
            except IntegrityError:
                raise _state_error("An import scan is already active", "IMPORT_SCAN_BUSY") from None
            self._publish(batch, payload)
            self._launch(batch.id, self._scan(batch, layout))
        return payload

    async def scan_upload(self, batch_id: int, **creator_options) -> dict:
        async with self._control:
            layout = self.storage.require_writable_layout()
            if batch_id in self._uploading:
                raise _state_error("Upload is still streaming")
            try:
                async with self.db.write_transaction() as session:
                    batch = await self._batch(session, batch_id)
                    self._require_status(batch, "uploading")
                    await self._configure_batch(session, batch, **creator_options)
                    if not batch.uploaded_files:
                        raise AppError(422, "IMPORT_EMPTY_UPLOAD", "Upload at least one file first")
                    batch.status, batch.current_stage = "scanning", "scanning"
                    batch.started_at = batch.updated_at = utc_now()
                    batch.expires_at = None
                    payload = (await self._batch_views(session, [batch]))[batch_id]
            except IntegrityError:
                raise _state_error("An import scan is already active", "IMPORT_SCAN_BUSY") from None
            self._publish(batch, payload)
            self._launch(batch.id, self._scan(batch, layout))
        return payload

    async def _collect_upload(self, reader: StagingSourceReader) -> ScanResult:
        async with self.db.read_session() as session:
            staged = list(
                await session.scalars(
                    select(ImportStagingFile)
                    .where(ImportStagingFile.batch_id == reader.batch_id)
                    .order_by(ImportStagingFile.id)
                )
            )
        return await run_file_io(reader.collect, staged)

    async def _scan(self, batch: ImportBatch, layout: LibraryLayout) -> None:
        try:
            self.storage.require_writable_layout()
            deadline = time.monotonic() + self.settings.import_scan_timeout_seconds
            canceled = self._cancels[batch.id].is_set
            if batch.mode == "directory":
                reader = self._directory_reader()
                # Leave part of the time budget for metadata parsing and hashing the scanned entries.
                scan = await run_file_io(
                    reader.scan,
                    batch.source_subpath or "",
                    recursive=bool(batch.recursive),
                    max_depth=self.settings.import_scan_max_depth,
                    max_entries=self.settings.import_scan_max_entries,
                    max_files=self.settings.import_scan_max_files,
                    deadline=deadline - self.settings.import_scan_timeout_seconds * 0.2,
                    canceled=canceled,
                )
            else:
                await self.storage.verify_writable_layout(layout)
                reader = StagingSourceReader(layout, batch.id)
                scan = await self._collect_upload(reader)
            creator_mode = batch.target_mode == "creator"
            strip_root = None
            if creator_mode and batch.mode == "upload" and batch.creator_strategy == "auto_dir":
                strip_root = upload_root_to_strip(
                    (file.rel_path for file in scan.files), batch.strip_upload_root
                )
                if strip_root is not None:
                    scan.warnings.add(STRIPPED_UPLOAD_ROOT)
            self.bus.import_progress(
                batch.id,
                {
                    "status": "scanning",
                    "current_stage": "grouping",
                    "scanned_entries": scan.entries,
                    "scanned_files": scan.scanned_files,
                },
            )
            groups = await run_file_io(
                group_files,
                reader,
                scan,
                source_subpath=batch.source_subpath or "",
                deadline=deadline,
                canceled=canceled,
            )
            seen = set()
            creator_seen, display_names = {}, {}
            if creator_mode:
                async with self.db.read_session() as session:
                    creator_index = await self._creator_index(session, batch.target_account_id)
            for index in range(0, len(groups), 200):
                items = []
                planning_timed_out = False
                for group in groups[index : index + 200]:
                    try:
                        if time.monotonic() >= deadline:
                            raise SourceError("SCAN_TIMEOUT", "Source scan timed out")
                        options = {"batch": batch, "strip_root": strip_root} if creator_mode else {}
                        item = await run_file_io(
                            make_item, batch.id, reader, group, deadline, canceled, **options
                        )
                    except SourceError as exc:
                        if exc.code != "SCAN_TIMEOUT":
                            raise
                        scan.truncation_reason = exc.code
                        planning_timed_out = True
                        break
                    items.append(item)
                async with self.db.read_session() as session:
                    for item in items:
                        if creator_mode:
                            await replan(
                                session,
                                item,
                                batch=batch,
                                creator_index=creator_index,
                                display_names=display_names,
                                seen=creator_seen,
                                default_selected=True,
                            )
                            continue
                        await replan(session, item, default_selected=True)
                        identity = item.effective_aweme_id
                        if identity and identity in seen and item.match_status in IMPORTABLE:
                            item.match_status, item.match_reason = (
                                "duplicate_skip",
                                "DUPLICATE_IN_BATCH",
                            )
                            item.warnings_json = json.dumps(
                                sorted(
                                    set(json.loads(item.warnings_json))
                                    | {
                                        "DUPLICATE_IN_BATCH",
                                    }
                                )
                            )
                            item.selected = 0
                            data = json.loads(item.parsed_metadata_json)
                            data["batch_duplicate"] = True
                            item.parsed_metadata_json = json.dumps(data)
                            diff = json.loads(item.diff_json)
                            item.diff_json = json.dumps(
                                {
                                    key: False if key.startswith("will_write_") else value
                                    for key, value in diff.items()
                                }
                            )
                        if identity and item.match_status in IMPORTABLE:
                            seen.add(identity)
                async with self.db.write_transaction() as session:
                    session.add_all(items)
                self.bus.import_progress(
                    batch.id,
                    {
                        "status": "scanning",
                        "current_stage": "planning",
                        "scanned_entries": scan.entries,
                        "scanned_files": scan.scanned_files,
                        "ignored_files": scan.ignored,
                    },
                )
                if planning_timed_out:
                    break
                await asyncio.sleep(0)
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch.id)
                await self._refresh_counts(session, batch)
                batch.status, batch.current_stage = "preview_ready", None
                batch.scanned_entries, batch.scanned_files, batch.ignored_files = (
                    scan.entries,
                    scan.scanned_files,
                    scan.ignored,
                )
                batch.preview_truncated = int(scan.truncation_reason is not None)
                batch.truncation_reason = scan.truncation_reason
                batch.warnings_json = json.dumps(sorted(scan.warnings))
                batch.expires_at = _future(hours=self.settings.import_preview_ttl_hours)
                batch.updated_at = utc_now()
                payload = (await self._batch_views(session, [batch]))[batch.id]
            self._publish(batch, payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(exc, OSError) and batch.mode == "upload":
                await self.storage.report_io_error(exc, root=layout.root)
            await self._fail(batch.id, exc, "IMPORT_SCAN_FAILED", layout=layout)

    @staticmethod
    async def _refresh_counts(session, batch: ImportBatch) -> None:
        counts = dict(
            (
                await session.execute(
                    select(ImportItem.match_status, func.count())
                    .where(ImportItem.batch_id == batch.id)
                    .group_by(ImportItem.match_status)
                )
            ).all()
        )
        for status, name in _MATCH_COUNTERS.items():
            setattr(batch, name, counts.get(status, 0))
        batch.items_total = sum(counts.values())
        batch.items_selected, batch.bytes_total = (
            await session.execute(
                select(
                    func.count(), func.coalesce(func.sum(ImportItem.total_source_bytes), 0)
                ).where(ImportItem.batch_id == batch.id, ImportItem.selected == 1)
            )
        ).one()
        batch.updated_at = utc_now()

    async def _replan_creator_items(
        self, session, batch: ImportBatch, items: list[ImportItem], index: CreatorIndex
    ) -> None:
        seen, display_names = {}, {}
        for item in items:
            await replan(
                session,
                item,
                batch=batch,
                creator_index=index,
                display_names=display_names,
                seen=seen,
            )
            if session.is_modified(item):
                item.updated_at = utc_now()

    @staticmethod
    async def _preview_items(session, batch_id: int) -> list[ImportItem]:
        return list(await session.scalars(_filtered_items(batch_id).order_by(ImportItem.id)))

    @staticmethod
    def _require_creator_batch(batch: ImportBatch) -> None:
        if batch.target_mode != "creator":
            raise AppError(422, "VALIDATION_ERROR", "This operation requires a creator import")

    def _creator_override(self, index: CreatorIndex, values: dict) -> str | None:
        if values.get("reset"):
            return None
        if (creator_id := values.get("creator_id")) is not None:
            if index.follow(creator_id) is None:
                raise not_found("Creator not found")
            return json.dumps({"creator_id": creator_id})
        if (name := values.get("create_name")) is not None:
            return json.dumps({"create_name": self._creator_name(name)}, ensure_ascii=False)
        return json.dumps({"unassigned": True})

    async def update_creator_config(self, batch_id: int, changes: dict) -> dict:
        changes = dict(changes)
        clear_overrides = changes.pop("clear_item_overrides", False)
        async with self._control, self.db.write_transaction() as session:
            batch = await self._batch(session, batch_id)
            self._require_status(batch, "uploading", "preview_ready")
            self._require_creator_batch(batch)
            await self._creator_account(session, batch)
            old_strategy, old_strip = batch.creator_strategy, batch.strip_upload_root
            self._apply_creator_config(batch, changes)
            await self._validate_creator_defaults(session, batch)
            if batch.status == "preview_ready":
                items = await self._preview_items(session, batch.id)
                if batch.mode == "upload" and (
                    batch.strip_upload_root != old_strip or batch.creator_strategy != old_strategy
                ):
                    paths = await session.scalars(
                        select(ImportStagingFile.rel_path).where(
                            ImportStagingFile.batch_id == batch.id
                        )
                    )
                    strip_root = (
                        upload_root_to_strip(paths, batch.strip_upload_root)
                        if batch.creator_strategy == "auto_dir"
                        else None
                    )
                    warnings = set(json.loads(batch.warnings_json))
                    warnings.discard(STRIPPED_UPLOAD_ROOT)
                    if strip_root is not None:
                        warnings.add(STRIPPED_UPLOAD_ROOT)
                    batch.warnings_json = json.dumps(sorted(warnings))
                    for item in items:
                        refresh_detected_creator(item, batch, strip_root)
                if clear_overrides:
                    for item in items:
                        item.creator_override_json = None
                index = await self._creator_index(session, batch.target_account_id)
                await self._replan_creator_items(session, batch, items, index)
                await self._refresh_counts(session, batch)
            batch.updated_at = utc_now()
            payload = (await self._batch_views(session, [batch]))[batch.id]
        self._publish(batch, payload)
        return payload

    async def remap_creator_group(
        self,
        batch_id: int,
        *,
        source_group_key=None,
        item_ids=None,
        target_creator_id=None,
        auto_select=False,
        **values,
    ) -> dict:
        async with self._control, self.db.write_transaction() as session:
            batch = await self._batch(session, batch_id)
            self._require_status(batch, "preview_ready")
            self._require_creator_batch(batch)
            await self._creator_account(session, batch)
            index = await self._creator_index(session, batch.target_account_id)
            override = self._creator_override(index, {"creator_id": target_creator_id, **values})
            items = await self._preview_items(session, batch.id)
            if item_ids is not None:
                ids = set(item_ids)
                matched = [item for item in items if item.id in ids]
                if len(matched) != len(ids):
                    raise not_found("Import item not found")
            else:
                matched = [item for item in items if item.creator_group_key == source_group_key]
                if not matched:
                    raise not_found("Import creator group not found")
            was_blocked = {item.id for item in matched if item.match_status in UNSELECTABLE}
            for item in matched:
                item.creator_override_json = override
            await self._replan_creator_items(session, batch, items, index)
            if auto_select:
                for item in matched:
                    if item.id in was_blocked and (
                        item.match_status in IMPORTABLE
                        or json.loads(item.diff_json).get("will_attach_creator")
                    ):
                        item.selected, item.updated_at = 1, utc_now()
            await self._refresh_counts(session, batch)
            payload = (await self._batch_views(session, [batch]))[batch.id]
        self._publish(batch, payload)
        return payload

    async def edit_item(self, batch_id: int, item_id: int, values: dict) -> dict:
        async with self.db.write_transaction() as session:
            batch = await self._batch(session, batch_id)
            self._require_status(batch, "preview_ready")
            item = await session.get(ImportItem, item_id)
            if item is None or item.batch_id != batch_id:
                raise not_found("Import item not found")
            previous_id = item.effective_aweme_id
            previous_status = item.match_status
            if values.get("reset_overrides") and values.get("overrides") is not None:
                raise AppError(422, "INVALID_IMPORT_OVERRIDE", "Choose either reset or overrides")
            if values.get("reset_overrides"):
                item.overrides_json = None
            elif values.get("overrides") is not None:
                patch = values["overrides"]
                prior = json.loads(item.overrides_json or "{}")
                for key, value in patch.items():
                    if value is None:
                        prior.pop("desc_text" if key in {"title", "display_title"} else key, None)
                try:
                    overrides = {**prior, **normalize_overrides(patch)}
                    if "aweme_id" in overrides and not valid_override_id(
                        item, overrides["aweme_id"]
                    ):
                        raise ValueError("Invalid work ID")
                except ValueError:
                    raise AppError(
                        422, "INVALID_IMPORT_OVERRIDE", "Invalid import override"
                    ) from None
                item.overrides_json = (
                    json.dumps(overrides, ensure_ascii=False) if overrides else None
                )
            if batch.target_mode == "creator":
                await self._creator_account(session, batch)
                index = await self._creator_index(session, batch.target_account_id)
                if values.get("creator_override") is not None:
                    item.creator_override_json = self._creator_override(
                        index, values["creator_override"]
                    )
                if {"creator_override", "overrides", "reset_overrides"} & values.keys():
                    items = await self._preview_items(session, batch_id)
                    await self._replan_creator_items(session, batch, items, index)
            else:
                if values.get("creator_override") is not None:
                    self._require_creator_batch(batch)
                await replan(session, item, check_batch=True)
            if values.get("selected") is not None:
                if values["selected"] and item.match_status in UNSELECTABLE:
                    raise AppError(
                        422,
                        "IMPORT_ITEM_NOT_SELECTABLE",
                        "Resolve the item issue before selecting it",
                    )
                item.selected = int(values["selected"])
            item.updated_at = utc_now()
            if (
                batch.target_mode == "library"
                and previous_id
                and (
                    previous_id != item.effective_aweme_id
                    or previous_status in IMPORTABLE
                    and item.match_status not in IMPORTABLE
                )
            ):
                for peer in await session.scalars(
                    select(ImportItem)
                    .where(
                        ImportItem.batch_id == batch_id,
                        ImportItem.id != item_id,
                        ImportItem.effective_aweme_id == previous_id,
                        ImportItem.match_reason.in_(
                            ("DUPLICATE_IN_BATCH", "DUPLICATE_AWEME_ID_IN_BATCH")
                        ),
                    )
                    .order_by(ImportItem.id)
                ):
                    await replan(session, peer, check_batch=True)
                    peer.updated_at = utc_now()
            await self._refresh_counts(session, batch)
            creator = (
                await session.get(Creator, item.target_creator_id)
                if item.target_creator_id
                else None
            )
            payload = (await self._batch_views(session, [batch]))[batch.id]
        self._publish(batch, payload)
        return item_payload(item, creator)

    async def bulk_select(self, batch_id: int, action: str, **filters) -> dict:
        async with self.db.write_transaction() as session:
            batch = await self._batch(session, batch_id)
            self._require_status(batch, "preview_ready")
            selected = int(action != "deselect_all")
            matched = _filtered_items(batch_id, **filters).with_only_columns(ImportItem.id)
            if selected:
                statuses = {"select_new": ("new",), "select_importable": IMPORTABLE}.get(
                    action,
                    (*IMPORTABLE, "duplicate_skip"),
                )
                matched = matched.where(ImportItem.match_status.in_(statuses))
            await session.execute(
                update(ImportItem)
                .where(ImportItem.id.in_(matched))
                .values(
                    selected=selected,
                    updated_at=utc_now(),
                )
            )
            await self._refresh_counts(session, batch)
            payload = (await self._batch_views(session, [batch]))[batch.id]
        self._publish(batch, payload)
        return {"items_selected": batch.items_selected, "batch": payload}

    async def commit(
        self,
        batch_id: int,
        attach_relation_on_duplicate: bool = False,
        attach_creator_on_duplicate: bool | None = None,
    ) -> dict:
        async with self._control:
            layout = self.storage.require_writable_layout()
            try:
                async with self.db.write_transaction() as session:
                    batch = await self._batch(session, batch_id)
                    self._require_status(batch, "preview_ready")
                    if batch.target_mode == "creator":
                        await self._creator_account(session, batch)
                        await self._validate_creator_defaults(session, batch)
                        index = await self._creator_index(session, batch.target_account_id)
                        items = await self._preview_items(session, batch_id)
                        await self._replan_creator_items(session, batch, items, index)
                        await self._refresh_counts(session, batch)
                        if attach_creator_on_duplicate is None:
                            attach_creator_on_duplicate = attach_relation_on_duplicate
                    elif attach_creator_on_duplicate:
                        self._require_creator_batch(batch)
                    if not batch.items_selected:
                        raise AppError(
                            422, "IMPORT_NO_SELECTION", "Select at least one item to import"
                        )
                    batch.status, batch.current_stage, batch.expires_at = "queued", "queued", None
                    batch.started_at = None
                    batch.updated_at = utc_now()
                    payload = (await self._batch_views(session, [batch]))[batch.id]
            except IntegrityError:
                raise _state_error(
                    "An import commit is already active", "IMPORT_COMMIT_BUSY"
                ) from None
            cancel = self._cancels[batch.id] = Event()
            self._publish(batch, payload)
            self._launch(
                batch.id,
                self._commit_batch(
                    layout,
                    batch.id,
                    attach_relation_on_duplicate,
                    bool(attach_creator_on_duplicate),
                    cancel,
                ),
            )
        return payload

    async def _commit_batch(
        self,
        layout: LibraryLayout,
        batch_id: int,
        attach_relation: bool,
        attach_creator: bool,
        cancel: Event,
    ) -> None:
        try:
            self.storage.require_writable_layout()
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                batch.status, batch.current_stage = "running", "importing"
                batch.started_at = batch.updated_at = utc_now()
                selected = (
                    await session.execute(
                        select(ImportItem.id, ImportItem.match_status, ImportItem.match_reason)
                        .where(ImportItem.batch_id == batch.id, ImportItem.selected == 1)
                        .order_by(ImportItem.id)
                    )
                ).all()
                payload = (await self._batch_views(session, [batch]))[batch.id]
            self._publish(batch, payload)
            reader = (
                self._directory_reader()
                if batch.mode == "directory"
                else StagingSourceReader(
                    layout,
                    batch_id,
                )
            )
            inflight: dict[int, int] = {}
            latest = batch

            def progress(item_id: int, label: str, size: int) -> None:
                inflight[item_id] = size
                self.bus.import_progress(
                    batch_id,
                    {
                        "status": "running",
                        "current_stage": "importing",
                        "current_label": label,
                        "items_processed": latest.items_processed,
                        "items_imported": latest.items_imported,
                        "items_merged": latest.items_merged,
                        "items_skipped": latest.items_skipped,
                        "items_failed": latest.items_failed,
                        "bytes_copied": latest.bytes_copied + sum(inflight.values()),
                    },
                )

            slots = asyncio.Semaphore(2)

            async def worker(items) -> None:
                nonlocal latest
                async with slots:
                    while not cancel.is_set() and (row := next(items, None)) is not None:
                        item_id, match_status, reason = row
                        result = await self._commit_item(
                            layout,
                            batch,
                            item_id,
                            reader,
                            attach_relation,
                            attach_creator,
                            cancel,
                            lambda label, size: progress(item_id, label, size),
                            duplicate_reason=reason if match_status == "duplicate_skip" else None,
                        )
                        inflight.pop(item_id, None)
                        if result.items_processed >= latest.items_processed:
                            latest = result
                        progress(item_id, "", 0)
                        inflight.pop(item_id, None)

            # Duplicate rows can depend on a work saved by another item in this batch.
            for statuses in (IMPORTABLE, ("duplicate_skip",)):
                items = iter(row for row in selected if row.match_status in statuses)
                storage_error = None
                try:
                    async with asyncio.TaskGroup() as group:
                        for _ in range(2):
                            group.create_task(worker(items))
                except* StorageUnavailableError as errors:
                    storage_error = errors.exceptions[0]
                if storage_error is not None:
                    raise storage_error
            await self._cleanup_finished(batch, layout=layout)
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                if cancel.is_set():
                    await session.execute(
                        update(ImportItem)
                        .where(
                            ImportItem.batch_id == batch.id,
                            ImportItem.selected == 1,
                            ImportItem.commit_status == "pending",
                        )
                        .values(commit_status="canceled", updated_at=utc_now())
                    )
                    self._finish_row(batch, "canceled")
                elif batch.items_failed:
                    status = (
                        "partial_succeeded"
                        if batch.items_imported + batch.items_merged + batch.items_skipped
                        else "failed"
                    )
                    self._finish_row(
                        batch, status, "IMPORT_ITEMS_FAILED", "Some import items failed"
                    )
                else:
                    self._finish_row(batch, "succeeded")
                payload = (await self._batch_views(session, [batch]))[batch.id]
            self._publish(batch, payload)
            if batch.status in {"failed", "partial_succeeded"}:
                await self._notify_failure(batch)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._fail(batch_id, exc, "IMPORT_COMMIT_FAILED", layout=layout)

    async def _commit_item(
        self,
        layout: LibraryLayout,
        batch,
        item_id,
        reader,
        attach_relation,
        attach_creator,
        cancel,
        progress,
        *,
        duplicate_reason: str | None,
    ) -> ImportBatch:
        async with self.db.write_transaction() as session:
            item = await session.get(ImportItem, item_id)
            item.commit_status, item.updated_at = "running", utc_now()
        progress(item.display_title or item.group_key, 0)
        stage = "skipped"
        warnings = set(json.loads(item.warnings_json))
        try:
            data, fields, kind, identity = effective_metadata(item)
            if cancel.is_set():
                raise SourceError("IMPORT_CANCELED", "Import batch was canceled")
            if not identity:
                raise SourceError("NO_PRIMARY_MEDIA", "No work ID was assigned during preview")
            creator_mode = batch.target_mode == "creator"
            plan = {
                "check_batch": not creator_mode,
                "duplicate_reason": duplicate_reason if creator_mode else None,
            }
            async with self.db.read_session() as session:
                await replan(session, item, **plan)
                matched = (
                    await session.get(Work, item.matched_work_id) if item.matched_work_id else None
                )
            lock_id = (
                matched.aweme_id if matched and item.match_status == "duplicate_skip" else identity
            )
            async with self.works.work_lock(lock_id), self.works.ingest_lock(lock_id):
                async with self.db.read_session() as session:
                    await replan(session, item, **plan)
                    work = (
                        await session.get(Work, item.matched_work_id)
                        if item.matched_work_id
                        else None
                    )
                    assets = (
                        list(
                            await session.scalars(
                                select(MediaAsset).where(
                                    MediaAsset.work_id == work.id,
                                )
                            )
                        )
                        if work
                        else []
                    )
                    collision = work is not None and work.aweme_id != lock_id
                warnings.update(json.loads(item.warnings_json))
                if collision:
                    # Content matching can discover a concurrent archive under a different ID.
                    # Retry from the stable match without acquiring two work locks.
                    raise SourceError(
                        "IMPORT_MATCH_CHANGED", "The matched work changed during import"
                    )
                if item.match_status in UNSELECTABLE:
                    raise SourceError(
                        item.match_reason or "IMPORT_MATCH_CHANGED",
                        "Item no longer matches its preview",
                    )
                if item.match_status == "duplicate_skip":
                    return await self._record_duplicate(
                        batch, item, work, attach_relation, attach_creator, fields, warnings
                    )
                files = json.loads(item.files_json)
                if identity != item.detected_aweme_id or item.is_local_id:
                    data["raw_refs"] = {}
                provenance = {
                    "schema_version": 1,
                    "mode": batch.mode,
                    "batch_id": batch.id,
                    "detected_format": item.detected_format,
                    "id_source": item.id_source,
                    "detected_aweme_id": item.detected_aweme_id,
                    "aweme_id": identity,
                    "imported_at": utc_now(),
                    "files": [
                        {
                            "rel_path": file["rel_path"],
                            "role": file["role"],
                            "sort_order": file["sort_order"],
                            "file_size_bytes": file["size"],
                        }
                        for file in files
                    ],
                }
                await self.storage.verify_writable_layout(layout)
                prepared = await prepare_work(
                    layout,
                    reader,
                    aweme_id=identity,
                    work_type=kind,
                    fields=fields,
                    data=data,
                    files=files,
                    existing=work,
                    existing_assets=assets,
                    source_payload=provenance,
                    creator_target={
                        "account_id": batch.target_account_id,
                        "creator_strategy": batch.creator_strategy,
                        "detected_source": item.detected_creator_source,
                        "detected_name": item.detected_creator_name,
                    }
                    if creator_mode
                    else None,
                    check_space=lambda size=0: self._check_space(layout, size),
                    canceled=cancel.is_set,
                    progress=lambda size: progress(item.display_title or item.group_key, size),
                )
                warnings.update(prepared.warnings)
                async with self.works.archive_transaction(layout=layout) as (session, affected):
                    creator = None
                    if creator_mode:
                        creator, creator_changed = await self._resolve_import_creator(
                            session, batch, item
                        )
                        fields = self._with_creator_author(fields, creator, work)
                    work, created, canceled_tasks, asset_warnings = await self.works.import_work(
                        session,
                        affected,
                        aweme_id=identity,
                        storage_rel_dir=prepared.storage_rel_dir,
                        work_type=kind,
                        metadata=self._probe_fields(fields, prepared.assets),
                        prepared=prepared.assets,
                        historical=prepared.historical,
                        has_raw_initial=prepared.has_raw_initial,
                        raw_latest_sha=prepared.raw_latest_sha,
                        has_import_source=prepared.has_import_source,
                        layout=layout,
                    )
                    warnings.update(asset_warnings)
                    stage = "imported" if created else "merged"
                    if creator:
                        attached = await self._attach_creator(session, creator, work.id, affected)
                    current = await self._record_item(
                        session,
                        item_id,
                        stage,
                        warnings,
                        work_id=work.id,
                        size=prepared.bytes_copied,
                        creator_id=creator.id if creator else None,
                    )
                if creator and (attached or creator_changed):
                    await self._publish_creator(creator, creator_changed)
                for task in canceled_tasks:
                    self.bus.publish("download.updated", download_payload(task))
                if batch.items_selected <= 20:
                    self.bus.publish(
                        "work.archived",
                        {
                            "id": work.id,
                            "work_id": work.id,
                            "aweme_id": work.aweme_id,
                            "archive_status": work.archive_status,
                            "batch_id": batch.id,
                        },
                    )
                return current
        except (asyncio.CancelledError, StorageUnavailableError):
            raise
        except Exception as exc:
            if isinstance(exc, OSError):
                await self.storage.report_io_error(exc, root=layout.root)
                if not self.storage.is_online:
                    self.storage.require_writable_layout()
            if isinstance(exc, (SourceError, AppError)):
                code, message = exc.code, str(exc)
            elif (
                isinstance(exc, DiskSpaceLowError)
                or isinstance(exc, OSError)
                and exc.errno in {28, 122}
            ):
                code, message = "DISK_SPACE_LOW", "Insufficient archive space"
            else:
                logger.warning(
                    "Import item %s failed in %s (%s)", item_id, stage, type(exc).__name__
                )
                code, message = "IMPORT_ITEM_FAILED", "Import item could not be saved"
            status = "canceled" if code == "IMPORT_CANCELED" else "failed"
            async with self.db.write_transaction() as session:
                return await self._record_item(
                    session, item_id, status, warnings, code=code, message=message
                )

    @staticmethod
    def _probe_fields(fields: dict, assets: dict) -> dict:
        values = dict(fields)
        visual = assets.get(("video_primary", 0)) or assets.get(("image_slide", 1))
        if visual:
            for field, key in (
                ("primary_width", "width"),
                ("primary_height", "height"),
                ("duration_ms", "duration_ms"),
                ("primary_codec", "video_codec"),
                ("primary_bitrate", "bitrate"),
                ("primary_fps", "fps"),
                ("is_h265", "is_h265"),
            ):
                if visual.get(key) is not None:
                    values.setdefault(field, visual[key])
        return values

    async def _resolve_import_creator(
        self, session, batch: ImportBatch, item: ImportItem
    ) -> tuple[Creator, Literal["created", "restored"] | None]:
        await self._creator_account(session, batch)
        now = utc_now()
        creator = None
        if item.creator_action == "match_existing":
            creator_id, seen = item.target_creator_id, set()
            while creator_id is not None and creator_id not in seen:
                seen.add(creator_id)
                candidate = await session.get(Creator, creator_id)
                if (
                    candidate is None
                    or candidate.account_id != batch.target_account_id
                    or candidate.platform != "douyin"
                ):
                    break
                if candidate.state != "merged":
                    creator = candidate
                    break
                creator_id = candidate.merged_into_creator_id
        elif item.creator_action == "create_local":
            name = item.target_creator_name
            normalized = normalize_creator_nickname(name)
            creator = await session.scalar(
                select(Creator).where(
                    Creator.account_id == batch.target_account_id,
                    Creator.platform == "douyin",
                    Creator.sec_uid.is_(None),
                    Creator.normalized_nickname == normalized,
                    Creator.state != "merged",
                )
            )
            if creator is None:
                creator = Creator(
                    account_id=batch.target_account_id,
                    nickname=name,
                    normalized_nickname=normalized,
                    origin="local_import",
                    sync_enabled=0,
                    created_at=now,
                    updated_at=now,
                )
                session.add(creator)
                await session.flush()
                record_change(session, "creator", creator.id, "upsert", now)
                return creator, "created"
        if creator is None:
            raise SourceError("TARGET_CREATOR_UNAVAILABLE", "The target creator is unavailable")
        restored = creator.state == "unsubscribed"
        if restored:
            creator.state, creator.unsubscribed_at, creator.sync_enabled = "active", None, 0
            creator.updated_at = now
            record_change(session, "creator", creator.id, "upsert", now)
        return creator, "restored" if restored else None

    @staticmethod
    def _with_creator_author(fields: dict, creator: Creator, work: Work | None) -> dict:
        nickname = fields.get("author_nickname")
        existing_nickname = work.author_nickname if work else None
        author = {**fields, "author_nickname": nickname or existing_nickname or creator.nickname}
        if (
            creator.sec_uid
            and not fields.get("author_sec_uid")
            and all(
                not name or normalize_creator_nickname(name) == creator.normalized_nickname
                for name in (nickname, existing_nickname)
            )
        ):
            author["author_sec_uid"] = creator.sec_uid
        return author

    async def _attach_creator(self, session, creator: Creator, work_id: int, affected: set) -> bool:
        already_local = await session.scalar(
            select(CreatorWork.has_local_source).where(
                CreatorWork.creator_id == creator.id,
                CreatorWork.work_id == work_id,
            )
        )
        await self.works.attach_local_creator_work(session, creator.id, work_id, utc_now())
        if not already_local:
            affected.add(work_id)
        return not already_local

    async def _publish_creator(
        self, creator: Creator, change: Literal["created", "restored"] | None
    ) -> None:
        self.bus.publish(
            "creator.updated",
            {
                "id": creator.id,
                "creator_id": creator.id,
                "account_id": creator.account_id,
                "state": creator.state,
            },
        )
        if change == "restored" and self.creator_meta_refresh is not None:
            await self.creator_meta_refresh(creator.id)

    async def _record_duplicate(
        self, batch, item, work, attach_relation, attach_creator, fields, warnings
    ) -> ImportBatch:
        async with self.works.archive_transaction() as (session, affected):
            if work:
                work = await session.get(Work, work.id)
            elif item.effective_aweme_id:
                work = await session.scalar(
                    select(Work).where(
                        Work.platform == "douyin",
                        Work.aweme_id == item.effective_aweme_id,
                    )
                )
            creator = None
            target_id = work.id if work else None
            now = utc_now()
            if (
                attach_relation
                and work
                and await self.works.attach_import_relation(session, work.id, now)
            ):
                affected.add(work.id)
            if attach_creator:
                if not work:
                    raise SourceError(
                        "IMPORT_DUPLICATE_WORK_UNAVAILABLE", "The duplicate work is unavailable"
                    )
                creator, creator_changed = await self._resolve_import_creator(session, batch, item)
                authors = self._with_creator_author(fields, creator, work)
                missing = self.works.import_metadata(
                    work,
                    {
                        key: authors[key]
                        for key in ("author_nickname", "author_sec_uid")
                        if key in authors
                    },
                )
                if missing:
                    for key, value in missing.items():
                        setattr(work, key, value)
                    work.updated_at = now
                    record_change(session, "work", work.id, "upsert", now)
                    affected.add(work.id)
                attached = await self._attach_creator(session, creator, work.id, affected)
            current = await self._record_item(
                session,
                item.id,
                "skipped",
                warnings,
                work_id=target_id,
                creator_id=creator.id if creator else None,
            )
        if creator and (attached or creator_changed):
            await self._publish_creator(creator, creator_changed)
        return current

    async def _record_item(
        self,
        session,
        item_id,
        status,
        warnings,
        *,
        work_id=None,
        size=0,
        code=None,
        message=None,
        creator_id=None,
    ) -> ImportBatch:
        item = await session.get(ImportItem, item_id)
        batch = await self._batch(session, item.batch_id)
        item.commit_status, item.committed_work_id = status, work_id
        item.warnings_json = json.dumps(sorted(warnings))
        item.error_code, item.error_message, item.updated_at = code, message, utc_now()
        if creator_id is not None:
            diff = json.loads(item.diff_json)
            diff["committed_creator_id"] = creator_id
            item.diff_json = json.dumps(diff)
        if status in _COMMIT_COUNTERS:
            batch.items_processed += 1
            key = _COMMIT_COUNTERS[status]
            setattr(batch, key, getattr(batch, key) + 1)
        batch.bytes_copied += size
        batch.updated_at = utc_now()
        return batch

    @staticmethod
    def _finish_row(batch: ImportBatch, status: str, code=None, message=None) -> None:
        batch.status, batch.current_stage, batch.current_label = status, None, None
        batch.error_code, batch.error_message = code, message
        batch.finished_at = batch.updated_at = utc_now()
        if status != "expired":
            batch.expires_at = None

    async def _cleanup_finished(
        self,
        batch: ImportBatch,
        *,
        layout: LibraryLayout | None = None,
    ) -> None:
        if batch.mode != "upload" or batch.id in self._uploading or not self.storage.is_writable:
            return
        layout = layout or self.layout
        if layout != self.layout:
            return
        try:
            await self.storage.verify_writable_layout(layout)
            await run_file_io(remove_staging_batch, layout, batch.id)
            async with self.db.write_transaction() as session:
                await session.execute(
                    delete(ImportStagingFile).where(ImportStagingFile.batch_id == batch.id)
                )
        except (StorageUnavailableError, StorageWriteFrozenError):
            pass
        except OSError as exc:
            await self.storage.report_io_error(exc, root=layout.root)
            logger.warning(
                "Import batch %s staging cleanup failed (%s)", batch.id, type(exc).__name__
            )

    async def _notify_failure(self, batch: ImportBatch) -> None:
        await self.notifier.notify(
            "warning",
            "import",
            batch.error_code or "IMPORT_FAILED",
            batch.error_message or "Import batch failed",
            detail={"batch_id": batch.id},
        )

    async def _fail(
        self,
        batch_id: int,
        error: Exception,
        code: str,
        *,
        layout: LibraryLayout,
    ) -> None:
        if isinstance(error, (SourceError, AppError)):
            code, message = error.code, str(error)
        else:
            logger.warning("Import batch %s failed (%s)", batch_id, type(error).__name__)
            message = "Import batch could not be completed"
        async with self.db.write_transaction() as session:
            batch = await self._batch(session, batch_id)
            if batch.status not in _ACTIVE:
                return
            if batch.status in {"queued", "running"}:
                await session.execute(
                    update(ImportItem)
                    .where(
                        ImportItem.batch_id == batch.id,
                        ImportItem.selected == 1,
                        ImportItem.commit_status.in_(("pending", "running")),
                    )
                    .values(commit_status="canceled", updated_at=utc_now())
                )
            status = "partial_succeeded" if batch.items_imported + batch.items_merged else "failed"
            self._finish_row(batch, status, code, message)
            payload = (await self._batch_views(session, [batch]))[batch_id]
        await self._cleanup_finished(batch, layout=layout)
        self._publish(batch, payload)
        await self._notify_failure(batch)

    async def cancel(self, batch_id: int) -> dict:
        cleanup = False
        task = None
        async with self._control:
            layout = self.layout if self.storage.is_writable else None
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                task = self._jobs.get(batch_id)
                if batch.status == "canceled":
                    return (await self._batch_views(session, [batch]))[batch_id]
                if batch.status in {"queued", "running"} and task and batch_id in self._cancels:
                    self._cancels[batch_id].set()
                else:
                    self._require_status(batch, "uploading", "scanning", "preview_ready")
                    if batch_id in self._uploading:
                        self._upload_canceled.add(batch_id)
                    if task is not None:
                        self._cancels[batch_id].set()
                        task.cancel()
                    self._finish_row(batch, "canceled")
                    cleanup = True
            if cleanup:
                self._publish(batch)
                if layout is not None:
                    await self._cleanup_finished(batch, layout=layout)
        if task is not None:
            await asyncio.wait((task,))
        return await self.get_batch(batch_id)

    async def delete(self, batch_id: int) -> None:
        async with self._control:
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                layout = self.storage.require_writable_layout() if batch.mode == "upload" else None
                if batch.status in _ACTIVE or batch_id in self._jobs or batch_id in self._uploading:
                    raise _state_error("Cancel an active import batch before deleting it")
                await session.delete(batch)
            if batch.mode == "upload" and layout is not None:
                await self._cleanup_finished(batch, layout=layout)

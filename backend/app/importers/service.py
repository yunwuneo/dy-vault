from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Coroutine
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app.api.errors import AppError
from app.api.v1.common import not_found, page_rows
from app.config import Settings
from app.db.models import (
    ImportBatch,
    ImportItem,
    ImportStagingFile,
    MediaAsset,
    Work,
    format_utc,
    utc_now,
)
from app.importers.committer import prepare_work
from app.importers.grouper import group_files
from app.importers.models import SourceError
from app.importers.planner import (
    IMPORTABLE,
    UNSELECTABLE,
    effective_metadata,
    make_item,
    normalize_overrides,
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
from app.repositories.works_repo import WorksRepository
from app.security.redaction import redact_text
from app.services.downloader import download_payload
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.services.runtime_settings import SettingsStore
from app.storage.atomic import run_file_io
from app.storage.disk_space import DiskSpaceLowError, check_disk_space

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
    payload["warnings"] = json.loads(batch.warnings_json)
    return payload


def item_payload(item: ImportItem) -> dict:
    payload = {
        column.name: getattr(item, column.name)
        for column in ImportItem.__table__.columns
        if not column.name.endswith("_json")
    }
    payload["is_local_id"] = bool(item.is_local_id)
    payload["selected"] = bool(item.selected)
    payload["parsed_metadata"] = json.loads(item.parsed_metadata_json)["fields"]
    payload["metadata_only"] = json.loads(item.parsed_metadata_json)["metadata_only"]
    payload["overrides"] = json.loads(item.overrides_json or "null")
    payload["diff"] = json.loads(item.diff_json)
    payload["warnings"] = json.loads(item.warnings_json)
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
    ):
        if value is not None:
            statement = statement.where(column == value)
    if edited_only:
        statement = statement.where(ImportItem.overrides_json.is_not(None))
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
        self.layout = works.layout
        self.settings = settings
        self.runtime = runtime
        self.bus = bus
        self.notifier = notifier
        self.directory = DirectorySourceReader(settings.import_dir) if settings.import_dir else None
        self._control = asyncio.Lock()
        self._upload_lock = asyncio.Lock()
        self._uploading: set[int] = set()
        self._upload_canceled: set[int] = set()
        self._cancels: dict[int, Event] = {}
        self._jobs: dict[int, asyncio.Task] = {}
        self._janitor: asyncio.Task | None = None

    def _publish(self, batch: ImportBatch) -> None:
        self.bus.publish("import.updated", batch_payload(batch))

    async def _check_space(self, extra_bytes: int = 0) -> None:
        await check_disk_space(
            self.layout.root,
            self.db.db_path.parent,
            self.runtime.current.min_free_disk_mb,
            extra_bytes=extra_bytes,
        )

    async def start(self) -> None:
        await run_file_io(self.layout.import_tmp_dir.mkdir, parents=True, exist_ok=True, mode=0o700)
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
        async with self._control:
            await self._expire(sweep=True)
        self._janitor = asyncio.create_task(self._expire_periodically())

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
            entries = await run_file_io(self._directory_reader().browse, subpath)
        except SourceError as exc:
            raise AppError(404, exc.code, str(exc)) from None
        return {
            "subpath": subpath,
            "parent_subpath": subpath.rpartition("/")[0] if subpath else None,
            "entries": entries,
        }

    @staticmethod
    async def _batch(session, batch_id: int) -> ImportBatch:
        batch = await session.get(ImportBatch, batch_id)
        if not batch:
            raise not_found("Import batch not found")
        return batch

    async def get_batch(self, batch_id: int) -> dict:
        async with self.db.read_session() as session:
            batch = await self._batch(session, batch_id)
        live = self.bus.live_import_progress.get(batch_id) if batch.status in _ACTIVE else None
        return batch_payload(batch, live)

    async def list_batches(self, *, page: int, page_size: int, mode=None, status=None) -> dict:
        statement = select(ImportBatch).order_by(ImportBatch.id.desc())
        if mode:
            statement = statement.where(ImportBatch.mode == mode)
        if status:
            statement = statement.where(ImportBatch.status == status)
        async with self.db.read_session() as session:
            rows, total = await page_rows(session, statement, page, page_size)
        return {
            "items": [batch_payload(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def list_items(self, batch_id: int, *, page: int, page_size: int, **filters) -> dict:
        async with self.db.read_session() as session:
            await self._batch(session, batch_id)
            statement = _filtered_items(batch_id, **filters).order_by(ImportItem.id)
            rows, total = await page_rows(session, statement, page, page_size)
        return {
            "items": [item_payload(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def _expire_periodically(self) -> None:
        while True:
            await asyncio.sleep(600)
            try:
                async with self._control:
                    await self._expire()
            except Exception as exc:
                logger.warning("Import staging cleanup failed (%s)", type(exc).__name__)

    async def _expire(self, *, sweep: bool = False) -> None:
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
        await run_file_io(cleanup_staging, self.layout, kept, sweep=sweep)
        for batch in expired:
            self._publish(batch)

    async def create_upload(self, note: str | None) -> dict:
        async with self._control:
            await self._expire()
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
                session.add(batch)
                await session.flush()
                batch.staging_rel_dir = f".tmp/imports/{batch.id}"
        self._publish(batch)
        return batch_payload(batch)

    async def upload(self, batch_id: int, request: Request) -> dict:
        async with self._upload_lock:
            try:
                async with self._control:
                    await self._expire()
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
                return await self._upload_stream(batch, site_used, request)
            finally:
                cleanup = batch_id in self._uploading
                self._uploading.discard(batch_id)
                self._upload_canceled.discard(batch_id)
                if cleanup:
                    async with self._control:
                        async with self.db.read_session() as session:
                            latest = await session.get(ImportBatch, batch_id)
                        if latest is not None and latest.status in _END:
                            await self._cleanup_finished(latest)

    async def _upload_stream(self, batch: ImportBatch, site_used: int, request: Request) -> dict:
        reader = StagingSourceReader(self.layout, batch.id)
        limits = (
            self.settings.import_max_upload_files - batch.uploaded_files,
            self.settings.import_max_upload_mb * MIB - batch.uploaded_bytes,
            8192 * MIB - site_used,
        )
        if min(limits) <= 0:
            raise AppError(413, "IMPORT_UPLOAD_LIMIT", "No upload staging quota remains")
        stack = ExitStack()
        try:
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
                    self._check_space,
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

    async def start_scan(self, subpath: str, recursive: bool, note: str | None) -> dict:
        subpath = self._subpath(subpath)
        reader = self._directory_reader()
        try:
            await run_file_io(reader.validate_directory, subpath)
        except SourceError as exc:
            raise AppError(404, exc.code, str(exc)) from None
        async with self._control:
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
                    session.add(batch)
                    await session.flush()
            except IntegrityError:
                raise _state_error("An import scan is already active", "IMPORT_SCAN_BUSY") from None
            self._publish(batch)
            self._launch(batch.id, self._scan(batch))
        return batch_payload(batch)

    async def scan_upload(self, batch_id: int) -> dict:
        async with self._control:
            if batch_id in self._uploading:
                raise _state_error("Upload is still streaming")
            try:
                async with self.db.write_transaction() as session:
                    batch = await self._batch(session, batch_id)
                    self._require_status(batch, "uploading")
                    if not batch.uploaded_files:
                        raise AppError(422, "IMPORT_EMPTY_UPLOAD", "Upload at least one file first")
                    batch.status, batch.current_stage = "scanning", "scanning"
                    batch.started_at = batch.updated_at = utc_now()
                    batch.expires_at = None
            except IntegrityError:
                raise _state_error("An import scan is already active", "IMPORT_SCAN_BUSY") from None
            self._publish(batch)
            self._launch(batch.id, self._scan(batch))
        return batch_payload(batch)

    async def _scan(self, batch: ImportBatch) -> None:
        try:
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
                reader = StagingSourceReader(self.layout, batch.id)
                async with self.db.read_session() as session:
                    staged = list(
                        await session.scalars(
                            select(ImportStagingFile)
                            .where(
                                ImportStagingFile.batch_id == batch.id,
                            )
                            .order_by(ImportStagingFile.id)
                        )
                    )
                scan = await run_file_io(reader.collect, staged)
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
            for index in range(0, len(groups), 200):
                items = []
                planning_timed_out = False
                for group in groups[index : index + 200]:
                    try:
                        if time.monotonic() >= deadline:
                            raise SourceError("SCAN_TIMEOUT", "Source scan timed out")
                        item = await run_file_io(
                            make_item, batch.id, reader, group, deadline, canceled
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
            self._publish(batch)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._fail(batch.id, exc, "IMPORT_SCAN_FAILED")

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
            if previous_id and (
                previous_id != item.effective_aweme_id
                or previous_status in IMPORTABLE and item.match_status not in IMPORTABLE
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
        self._publish(batch)
        return item_payload(item)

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
        self._publish(batch)
        return {"items_selected": batch.items_selected, "batch": batch_payload(batch)}

    async def commit(self, batch_id: int, attach_duplicate: bool) -> dict:
        async with self._control:
            try:
                async with self.db.write_transaction() as session:
                    batch = await self._batch(session, batch_id)
                    self._require_status(batch, "preview_ready")
                    if not batch.items_selected:
                        raise AppError(
                            422, "IMPORT_NO_SELECTION", "Select at least one item to import"
                        )
                    batch.status, batch.current_stage, batch.expires_at = "queued", "queued", None
                    batch.started_at = None
                    batch.updated_at = utc_now()
            except IntegrityError:
                raise _state_error(
                    "An import commit is already active", "IMPORT_COMMIT_BUSY"
                ) from None
            cancel = self._cancels[batch.id] = Event()
            self._publish(batch)
            self._launch(batch.id, self._commit_batch(batch.id, attach_duplicate, cancel))
        return batch_payload(batch)

    async def _commit_batch(self, batch_id: int, attach_duplicate: bool, cancel: Event) -> None:
        try:
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                batch.status, batch.current_stage = "running", "importing"
                batch.started_at = batch.updated_at = utc_now()
                ids = iter(
                    (
                        await session.scalars(
                            select(ImportItem.id)
                            .where(
                                ImportItem.batch_id == batch.id,
                                ImportItem.selected == 1,
                            )
                            .order_by(ImportItem.id)
                        )
                    ).all()
                )
            self._publish(batch)
            reader = (
                self._directory_reader()
                if batch.mode == "directory"
                else StagingSourceReader(
                    self.layout,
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

            async def worker() -> None:
                nonlocal latest
                async with slots:
                    while not cancel.is_set() and (item_id := next(ids, None)) is not None:
                        result = await self._commit_item(
                            batch,
                            item_id,
                            reader,
                            attach_duplicate,
                            cancel,
                            lambda label, size: progress(item_id, label, size),
                        )
                        inflight.pop(item_id, None)
                        if result.items_processed >= latest.items_processed:
                            latest = result
                        progress(item_id, "", 0)
                        inflight.pop(item_id, None)

            async with asyncio.TaskGroup() as group:
                for _ in range(2):
                    group.create_task(worker())
            await self._cleanup_finished(batch)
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
            self._publish(batch)
            if batch.status in {"failed", "partial_succeeded"}:
                await self._notify_failure(batch)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._fail(batch_id, exc, "IMPORT_COMMIT_FAILED")

    async def _commit_item(
        self, batch, item_id, reader, attach_duplicate, cancel, progress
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
            async with self.db.read_session() as session:
                await replan(session, item, check_batch=True)
                matched = (
                    await session.get(Work, item.matched_work_id) if item.matched_work_id else None
                )
            lock_id = (
                matched.aweme_id if matched and item.match_status == "duplicate_skip" else identity
            )
            async with self.works.work_lock(lock_id), self.works.ingest_lock(lock_id):
                async with self.db.read_session() as session:
                    await replan(session, item, check_batch=True)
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
                        batch, item, work, attach_duplicate, warnings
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
                prepared = await prepare_work(
                    self.layout,
                    reader,
                    aweme_id=identity,
                    work_type=kind,
                    fields=fields,
                    data=data,
                    files=files,
                    existing=work,
                    existing_assets=assets,
                    source_payload=provenance,
                    check_space=self._check_space,
                    canceled=cancel.is_set,
                    progress=lambda size: progress(item.display_title or item.group_key, size),
                )
                warnings.update(prepared.warnings)
                async with self.works.archive_transaction() as (session, affected):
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
                    )
                    warnings.update(asset_warnings)
                    stage = "imported" if created else "merged"
                    current = await self._record_item(
                        session,
                        item_id,
                        stage,
                        warnings,
                        work_id=work.id,
                        size=prepared.bytes_copied,
                    )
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
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(exc, SourceError):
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

    async def _record_duplicate(self, batch, item, work, attach, warnings) -> ImportBatch:
        async with self.works.archive_transaction() as (session, affected):
            target_id = work.id if work else None
            if target_id is None and item.effective_aweme_id:
                target_id = await session.scalar(
                    select(Work.id).where(
                        Work.platform == "douyin",
                        Work.aweme_id == item.effective_aweme_id,
                    )
                )
            if (
                attach
                and target_id
                and await self.works.attach_import_relation(session, target_id, utc_now())
            ):
                affected.add(target_id)
            return await self._record_item(session, item.id, "skipped", warnings, work_id=target_id)

    async def _record_item(
        self, session, item_id, status, warnings, *, work_id=None, size=0, code=None, message=None
    ) -> ImportBatch:
        item = await session.get(ImportItem, item_id)
        batch = await self._batch(session, item.batch_id)
        item.commit_status, item.committed_work_id = status, work_id
        item.warnings_json = json.dumps(sorted(warnings))
        item.error_code, item.error_message, item.updated_at = code, message, utc_now()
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

    async def _cleanup_finished(self, batch: ImportBatch) -> None:
        if batch.mode != "upload" or batch.id in self._uploading:
            return
        try:
            await run_file_io(remove_staging_batch, self.layout, batch.id)
            async with self.db.write_transaction() as session:
                await session.execute(
                    delete(ImportStagingFile).where(ImportStagingFile.batch_id == batch.id)
                )
        except OSError as exc:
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

    async def _fail(self, batch_id: int, error: Exception, code: str) -> None:
        if isinstance(error, SourceError):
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
        await self._cleanup_finished(batch)
        self._publish(batch)
        await self._notify_failure(batch)

    async def cancel(self, batch_id: int) -> dict:
        cleanup = False
        task = None
        async with self._control:
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                task = self._jobs.get(batch_id)
                if batch.status == "canceled":
                    return batch_payload(batch)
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
        if task is not None:
            await asyncio.wait((task,))
        if cleanup:
            await self._cleanup_finished(batch)
        return await self.get_batch(batch_id)

    async def delete(self, batch_id: int) -> None:
        async with self._control:
            async with self.db.write_transaction() as session:
                batch = await self._batch(session, batch_id)
                if batch.status in _ACTIVE or batch_id in self._jobs or batch_id in self._uploading:
                    raise _state_error("Cancel an active import batch before deleting it")
                await session.delete(batch)
            if batch.mode == "upload":
                await run_file_io(remove_staging_batch, self.layout, batch_id)

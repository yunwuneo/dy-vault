"""External archive storage management and migration orchestration."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import Counter
from contextlib import AsyncExitStack, ExitStack, suppress
from pathlib import Path
from threading import Event
from typing import Any

from sqlalchemy import and_, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

from app.api.errors import AppError
from app.api.v1.schemas import StorageMigrationView
from app.db.models import (
    AppSetting,
    Collection,
    DownloadTask,
    MediaAsset,
    StorageMigration,
    SyncJob,
    Work,
    utc_now,
)
from app.db.session import DatabaseManager
from app.repositories.system_stats import _read_disk_usage
from app.services.event_bus import EventBus
from app.services.notifier import Notifier
from app.storage.atomic import run_file_io
from app.storage.layout import LibraryLayout
from app.storage.manager import STORAGE_CONFIG_KEY, StorageManager
from app.storage.migration import (
    SPACE_ERRORS,
    MigrationCanceled,
    append_manifest,
    bytes_to_copy,
    check_canceled,
    cleanup_file,
    copy_file,
    create_archive_directory,
    open_manifest,
    prepare_target,
    relative_parts,
    remove_manifest,
    remove_migration_parts,
    sample_matches,
    scan_source,
    seal_manifest,
    staging_directory,
    target_available_bytes,
    validate_work_directory,
    verified_manifest,
)
from app.storage.paths import (
    StoragePathError,
    StorageProbe,
    check_separate_roots,
    get_mount_info_for_path,
    list_mount_candidates,
    normalize_vault_id,
    open_storage_directory,
    physical_identity,
    probe_storage_path,
    read_vault_marker,
    validate_storage_path,
    write_vault_marker_once,
)

logger = logging.getLogger(__name__)


def _now() -> float:
    return time.monotonic()


def _safe_error(code: str, message: str, **details: Any) -> AppError:
    return AppError(409, code, message, details)


def _failure(code: str, rel: str | None, message: str) -> dict[str, str]:
    if rel:
        try:
            relative_parts(rel)
        except ValueError:
            rel = None
    return {"code": code, "rel": rel or "", "message": message}


def _migration_view(
    row: StorageMigration, current_root: Path, progress: dict[str, Any] | None = None
) -> dict[str, Any]:
    values = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    if progress and row.status == "running" and row.current_stage == "copying":
        values.update({key: value for key, value in progress.items() if key != "current_stage"})
    for key in ("failures", "cleanup_failures"):
        try:
            values[key] = json.loads(values.pop(f"{key}_json") or "[]")
        except (TypeError, json.JSONDecodeError):
            values[key] = []
    values["can_cleanup_source"] = (
        row.mode == "migrate"
        and row.status == "succeeded"
        and row.cleanup_status in {"pending", "partial", "failed", "interrupted"}
        and row.manifest_rel_name is not None
        and Path(row.target_path) == current_root
    )
    values["cleanup_blocked_reason"] = (
        None
        if values["can_cleanup_source"]
        else "STORAGE_CLEANUP_SUPERSEDED"
        if row.status == "succeeded" and Path(row.target_path) != current_root
        else "SOURCE_CLEANUP_NOT_AVAILABLE"
    )
    return values


class StorageMigrationService:
    def __init__(
        self,
        storage: StorageManager,
        db: DatabaseManager,
        coordinator,
        importer,
        creators,
        downloader,
        bus: EventBus,
        notifier: Notifier,
        *,
        app_state: State | None = None,
    ) -> None:
        self.storage = storage
        self.db = db
        self.coordinator = coordinator
        self.importer = importer
        self.creators = creators
        self.downloader = downloader
        self.bus = bus
        self.notifier = notifier
        self.app_state = app_state
        self.settings = storage._settings
        self._operation_lock = asyncio.Lock()
        self._active_migrations: set[int] = set()
        self._tasks: dict[int, asyncio.Task] = {}
        self._cleanup_tasks: dict[int, asyncio.Task] = {}
        self._cancel: dict[int, Event] = {}
        self._cleanup_cancel: dict[int, Event] = {}
        self._last_recover = float("-inf")
        self._closing = False

    def has_active_migration(self) -> bool:
        return bool(self._active_migrations)

    def _operation_in_progress(self) -> bool:
        return bool(
            self.has_active_migration() or self._tasks or self._cleanup_tasks
            or self.storage.write_frozen
        )

    def _cancel_requested(self, migration_id: int, status: str, cleanup_status: str) -> bool:
        cancel = self._cancel.get(migration_id) if status == "running" else None
        cleanup = self._cleanup_cancel.get(migration_id) if cleanup_status == "running" else None
        return bool(cancel and cancel.is_set() or cleanup and cleanup.is_set())

    def _view(self, row: StorageMigration) -> dict[str, Any]:
        values = _migration_view(
            row, self.storage.configured_dir, self.bus.live_storage_progress.get(row.id)
        )
        values["cancel_requested"] = self._cancel_requested(row.id, row.status, row.cleanup_status)
        return values

    def _publish_migration(self, row: StorageMigration) -> None:
        payload = StorageMigrationView.model_validate(self._view(row)).model_dump()
        self.bus.publish("storage.migration.updated", payload)

    def _status_payload(self) -> dict[str, Any]:
        layout = self.storage.layout if self.storage.is_readable else None
        return {
            "source": self.storage.source,
            "health": self.storage.health_status,
            "health_code": self.storage.health_code,
            "health_message": self.storage.health_message,
            "checked_at": self.storage.checked_at,
            "vault_id": self.storage.vault_id,
            "fs_type": self.storage.fs_type,
            "mount_point": self.storage.mount_point,
            "is_network_fs": self.storage.is_network_fs,
            "supports_hardlink": self.storage.supports_hardlink,
            "configured": self.storage.source == "database",
            "configured_path": str(self.storage.configured_dir),
            "default_path": str(self.storage.default_dir),
            "library": {
                "available": layout is not None,
                "writable": self.storage.is_writable,
                "root": str(layout.root) if layout else None,
            },
        }

    async def get_status(self) -> dict[str, Any]:
        async def disk_usage(path: Path, label: str) -> tuple:
            try:
                return await self.storage.run_probe(lambda: _read_disk_usage(path, label))
            except (OSError, TimeoutError):
                return None, None, None, None

        status = self._status_payload()
        disk = await asyncio.gather(
            disk_usage(self.settings.data_dir, "data"),
            disk_usage(Path(status["configured_path"]), "library")
            if status["library"]["available"]
            else asyncio.sleep(0, result=(None, None, None, None)),
        )
        data_mount = get_mount_info_for_path(self.settings.data_dir)
        async with self.db.read_session() as session:
            result = await session.execute(
                select(
                    func.count(func.distinct(Work.id)),
                    func.count(MediaAsset.id),
                    func.coalesce(func.sum(MediaAsset.file_size_bytes), 0),
                )
                .select_from(Work)
                .outerjoin(
                    MediaAsset, and_(MediaAsset.work_id == Work.id, MediaAsset.status == "ready")
                )
            )
            works = result.one()
            blockers = await self._inspect_blockers(session)
            active = await session.scalar(
                select(StorageMigration)
                .where(
                    StorageMigration.status.in_(("running", "switching"))
                    | (StorageMigration.cleanup_status == "running")
                )
                .order_by(StorageMigration.id.desc())
            )
            latest = await session.scalar(
                select(StorageMigration).order_by(StorageMigration.id.desc())
            )
        return {
            **status,
            "data_fs_type": data_mount.fs_type if data_mount else None,
            "data": {"total_bytes": disk[0][0], "used_bytes": disk[0][1], "free_bytes": disk[0][2]},
            "library_disk": {
                "total_bytes": disk[1][0],
                "used_bytes": disk[1][1],
                "free_bytes": disk[1][2],
            },
            "same_filesystem_as_data": None
            if disk[0][3] is None or disk[1][3] is None
            else disk[0][3] == disk[1][3],
            "works_count": works[0],
            "media_files_count": works[1],
            "media_total_bytes": works[2] or 0,
            "service_uid": os.getuid(),
            "service_gid": os.getgid(),
            "blockers": blockers,
            "active_migration": self._view(active) if active else None,
            "latest_migration": self._view(latest) if latest else None,
        }

    async def reload(self) -> dict[str, Any]:
        async with self._operation_lock:
            if not self._operation_in_progress():
                old = self.storage.health_status
                await self.storage.recheck_health()
                if old != "online" and self.storage.is_online:
                    await self._online_initialization()
                    await self.notifier.notify(
                        "info", "system", "STORAGE_RECOVERED", "Archive storage recovered"
                    )
            return await self.get_status()

    async def maybe_auto_recover(self, min_interval_sec: float = 60.0) -> None:
        if _now() - self._last_recover < min_interval_sec:
            return
        self._last_recover = _now()
        await self.reload()

    async def _online_initialization(self) -> None:
        try:
            if self.storage.is_writable:
                await self.importer.ensure_staging_ready()
                await self.coordinator.on_storage_online()
        except (AppError, OSError, TimeoutError) as exc:
            logger.warning("Archive services could not resume (%s)", type(exc).__name__)
            if isinstance(exc, OSError):
                await self.storage.report_io_error(exc, root=self.storage.configured_dir)
        finally:
            self.creators.resume_meta_refresh()

    async def list_mounts(self) -> dict[str, Any]:
        try:
            mounts = await self.storage.run_probe(
                lambda: list_mount_candidates(
                    allowed_roots=self.settings.storage_allowed_roots,
                    current_dir=self.storage.configured_dir,
                    data_dir=self.settings.data_dir,
                    import_dir=self.settings.import_dir,
                    frontend_dist_dir=self.settings.frontend_dist_dir,
                )
            )
        except (OSError, TimeoutError):
            raise AppError(
                503, "STORAGE_PROBE_UNAVAILABLE", "Mount inspection is unavailable"
            ) from None
        return {
            "mounts": [{**mount.__dict__, "path": str(mount.path)} for mount in mounts],
            "allowed_roots": [str(p) for p in self.settings.storage_allowed_roots],
            "checked_at": utc_now(),
        }

    def _target_restrictions(self, path: str | Path, *, default: bool) -> dict[str, Any]:
        current = self.storage.configured_dir
        return {
            "allowed_roots": () if default else self.settings.storage_allowed_roots,
            "data_dir": self.settings.data_dir,
            "import_dir": self.settings.import_dir,
            "frontend_dist_dir": self.settings.frontend_dist_dir,
            "current_dir": None if default and path == current else current,
        }

    async def _probe_target(self, path: str | Path, *, default: bool = False) -> StorageProbe:
        restrictions = self._target_restrictions(path, default=default)
        return await self.storage.run_probe(
            lambda: probe_storage_path(path, **restrictions)
        )

    async def _target_capacity(self, probe: StorageProbe) -> tuple:
        path = probe.path
        if not probe.exists:
            # Use the nearest existing parent for a prospective directory.
            path = await self.storage.run_probe(lambda: next(p for p in path.parents if p.is_dir()))
        return await self.storage.run_probe(lambda: _read_disk_usage(path, "target"))

    def _marker_mismatch(self, probe: StorageProbe) -> bool:
        return bool(
            probe.marker
            and self.storage.vault_id
            and probe.marker.vault_id != self.storage.vault_id
        )

    async def probe(self, raw_path: str) -> dict[str, Any]:
        identity = {"service_uid": os.getuid(), "service_gid": os.getgid()}
        try:
            probe = await self._probe_target(raw_path)
            capacity = await self._target_capacity(probe)
        except StoragePathError as exc:
            if exc.code == "STORAGE_PATH_INVALID":
                raise AppError(422, exc.code, "Invalid storage directory path") from None
            return {
                **identity,
                "valid": False,
                "checked_at": utc_now(),
                "error_code": exc.code,
                "error_message": str(exc),
            }
        except (OSError, TimeoutError):
            raise AppError(
                503, "STORAGE_PROBE_UNAVAILABLE", "Storage inspection is unavailable"
            ) from None

        async with self.db.read_session() as session:
            ready = Work.archive_status == "archived"
            count = await session.scalar(select(func.count()).select_from(Work).where(ready)) or 0
            recent = (
                select(Work.id)
                .where(ready)
                .order_by(Work.updated_at.desc(), Work.id.desc())
                .limit(20)
            )
            samples = {work_id: [] for work_id in await session.scalars(recent)}
            assets = await session.execute(
                select(MediaAsset.work_id, MediaAsset.rel_path).where(
                    MediaAsset.work_id.in_(samples),
                    MediaAsset.status == "ready",
                    MediaAsset.rel_path.is_not(None),
                )
            )
            for work_id, rel in assets:
                samples[work_id].append(rel)
            total = (
                await session.scalar(
                    select(func.coalesce(func.sum(MediaAsset.file_size_bytes), 0)).where(
                        MediaAsset.status == "ready"
                    )
                )
                or 0
            )
        try:
            matched = (
                await self.storage.run_probe(
                    lambda: sample_matches(probe.path, list(samples.values()))
                )
                if probe.exists and samples
                else 0
            )
        except (OSError, TimeoutError):
            raise AppError(
                503, "STORAGE_PROBE_UNAVAILABLE", "Storage inspection is unavailable"
            ) from None
        reserve = self.coordinator.settings.current.min_free_disk_mb * 1024 * 1024
        required = (total * 105 + 99) // 100 + reserve
        return {
            **identity,
            "valid": True,
            "checked_at": utc_now(),
            "path": str(probe.path),
            "exists": probe.exists,
            "creatable": probe.creatable,
            "writable": probe.writable,
            "read_only_fs": probe.read_only_fs,
            "fs_type": probe.fs_type,
            "mount_point": str(probe.mount_point) if probe.mount_point else None,
            "is_network_fs": probe.is_network_fs,
            "supports_hardlink": probe.supports_hardlink,
            "max_file_bytes": probe.max_file_bytes,
            "total_bytes": capacity[0],
            "used_bytes": capacity[1],
            "free_bytes": capacity[2],
            "vault_id": probe.marker.vault_id if probe.marker else None,
            "is_empty": probe.is_empty,
            "has_unrelated_entries": probe.has_unrelated_entries,
            "existing_works_count": probe.existing_works_count,
            "works_count_truncated": probe.works_count_truncated,
            "db_ready_works_count": count,
            "sample_checked_works": len(samples),
            "sample_matched_works": matched,
            "estimated_required_bytes": required,
            "reserve_bytes": reserve,
            "sufficient_space_for_migrate": None
            if capacity[2] is None
            else capacity[2] >= required,
            "requires_non_empty_confirmation": probe.has_unrelated_entries,
            "requires_mismatch_confirmation": probe.marker is None or self._marker_mismatch(probe),
            "warnings": list(probe.warnings),
        }

    async def _inspect_blockers(self, session: AsyncSession) -> dict[str, Any]:
        jobs = (
            await session.scalar(
                select(func.count())
                .select_from(SyncJob)
                .where(SyncJob.status.in_(("queued", "running")))
            )
            or 0
        )
        downloads = (
            await session.scalar(
                select(func.count())
                .select_from(DownloadTask)
                .where(DownloadTask.status == "running")
            )
            or 0
        )
        imports, staged = await self.importer.inspect_storage_blockers(session)
        return {
            "active_sync_jobs": max(jobs, int(self.coordinator.has_active_workers())),
            "active_download_tasks": max(downloads, int(self.downloader.has_running())),
            "active_import_batches": imports,
            "staged_upload_batches": staged,
        }

    def _ensure_idle(self) -> None:
        if self._operation_in_progress():
            raise _safe_error("STORAGE_MIGRATION_ACTIVE", "Another storage operation is active")

    async def _admit_target(
        self,
        path: str | Path,
        *,
        confirm_non_empty: bool,
        confirm_mismatch: bool,
        switching: bool,
        default: bool = False,
    ) -> StorageProbe:
        try:
            probe = await self._probe_target(path, default=default)
        except StoragePathError as exc:
            raise _safe_error(exc.code, str(exc)) from None
        except (OSError, TimeoutError):
            raise _safe_error(
                "STORAGE_PROBE_UNAVAILABLE", "Storage inspection is unavailable"
            ) from None
        if not (probe.writable if probe.exists else probe.creatable and (default or not switching)):
            raise _safe_error(
                "STORAGE_TARGET_NOT_WRITABLE", "Target archive is unavailable for writing"
            )

        non_empty = probe.has_unrelated_entries and not confirm_non_empty
        mismatch = (
            self._marker_mismatch(probe) or switching and probe.marker is None
        ) and not confirm_mismatch
        if non_empty or mismatch:
            raise _safe_error(
                "STORAGE_CONFIRMATION_REQUIRED",
                "Target storage requires confirmation",
                requires_non_empty_confirmation=non_empty,
                requires_mismatch_confirmation=mismatch,
            )
        return probe

    async def _freeze(self, discard: bool) -> None:
        async with (
            self.coordinator.startup_lock,
            self.coordinator.enqueue_lock,
            self.importer.control_lock,
        ):
            async with self.db.read_session() as session:
                blockers = await self._inspect_blockers(session)
            staged = blockers.pop("staged_upload_batches")
            if any(blockers.values()):
                raise _safe_error(
                    "STORAGE_BUSY",
                    "Archive storage has active work",
                    **blockers,
                    staged_batch_ids=staged,
                )
            if staged and not discard:
                raise _safe_error(
                    "STORAGE_IMPORT_STAGING_ACTIVE",
                    "Upload previews must be discarded first",
                    staged_batch_ids=staged,
                )
            async with self.storage.state_lock:
                layout = self.storage.layout if self.storage.is_writable else None
                self.storage.write_frozen = True
            if staged:
                try:
                    await self.importer.discard_staged_uploads_locked(layout, staged)
                except BaseException:
                    self._unfreeze()
                    raise

        try:
            await self.creators.pause_meta_refresh(timeout=10.0)
        except BaseException as exc:
            self._unfreeze()
            if isinstance(exc, TimeoutError):
                raise _safe_error("STORAGE_BUSY", "Metadata refresh did not stop in time") from None
            raise

    def _unfreeze(self) -> None:
        self.storage.write_frozen = False
        self.creators.resume_meta_refresh()

    async def _begin(
        self,
        *,
        mode: str,
        target: Path,
        source_policy: str,
        conflict_policy: str,
        verify_readback: bool,
        allow_missing_source_files: bool,
        discard_staged_uploads: bool,
    ) -> StorageMigration:
        await self._freeze(discard_staged_uploads)
        try:
            async with self.db.write_transaction() as session:
                row = StorageMigration(
                    mode=mode,
                    status="running",
                    source_path=str(self.storage.configured_dir),
                    target_path=str(target),
                    source_policy=source_policy,
                    conflict_policy=conflict_policy,
                    verify_readback=int(verify_readback),
                    allow_missing_source_files=int(allow_missing_source_files),
                    current_stage="preparing",
                    started_at=utc_now(),
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
                session.add(row)
                await session.flush()
        except BaseException as exc:
            self._unfreeze()
            if isinstance(exc, IntegrityError):
                raise _safe_error(
                    "STORAGE_MIGRATION_ACTIVE", "Another storage operation is active"
                ) from None
            raise
        self._active_migrations.add(row.id)
        self._publish_migration(row)
        return row

    async def start_migration(self, target_path: str, **options: Any) -> dict[str, Any]:
        async with self._operation_lock:
            self._ensure_idle()
            if (
                self.storage.health_status == "offline"
                or self.storage.health_status == "read_only"
                and options.get("source_policy") == "delete_source"
            ):
                raise _safe_error(
                    "STORAGE_SOURCE_NOT_ONLINE", "Source archive is unavailable for this operation"
                )
            probe = await self._admit_target(
                target_path,
                switching=False,
                confirm_non_empty=options["confirm_non_empty"],
                confirm_mismatch=options["confirm_mismatch"],
            )
            row = await self._begin(
                mode="migrate",
                target=probe.path,
                source_policy=options["source_policy"],
                conflict_policy=options["conflict_policy"],
                verify_readback=options["verify_readback"],
                allow_missing_source_files=options["allow_missing_source_files"],
                discard_staged_uploads=options["discard_staged_uploads"],
            )
            cancel = self._cancel[row.id] = Event()
            self._tasks[row.id] = asyncio.create_task(self._run_migration(row, probe, cancel))
            return self._view(row)

    async def _load_row(self, migration_id: int) -> StorageMigration:
        async with self.db.read_session() as session:
            row = await session.get(StorageMigration, migration_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Storage migration not found")
        return row

    async def _update(self, migration_id: int, **values: Any) -> StorageMigration:
        async with self.db.write_transaction() as session:
            row = await session.get(StorageMigration, migration_id)
            row.updated_at = utc_now()
            for key, value in values.items():
                setattr(row, key, value)
        if row.status not in {"running", "switching"}:
            self._active_migrations.discard(row.id)
        self._publish_migration(row)
        return row

    async def _switch_commit(
        self, migration_id: int, probe: StorageProbe, vault_id: str, *, default: bool = False
    ) -> StorageMigration:
        layout = await self.storage.run_probe(lambda: LibraryLayout(probe.path))
        vault_id = normalize_vault_id(vault_id)

        async def commit() -> StorageMigration:
            committed = False

            async def apply_layout(_session: AsyncSession) -> None:
                nonlocal committed
                committed = True
                self.storage.apply_switched_layout(
                    layout,
                    vault_id,
                    probe=probe,
                    source="env_default" if default else "database",
                )
                if self.app_state is not None:
                    self.app_state.library_layout = layout
                self.storage.write_frozen = False
                self._active_migrations.discard(migration_id)

            async with self.storage.state_lock:
                try:
                    async with self.db.write_transaction(after_commit=apply_layout) as session:
                        now = utc_now()
                        if default:
                            await session.execute(
                                delete(AppSetting).where(AppSetting.key == STORAGE_CONFIG_KEY)
                            )
                        else:
                            await session.merge(
                                AppSetting(
                                    key=STORAGE_CONFIG_KEY,
                                    value_json=json.dumps(
                                        {
                                            "schema_version": 1,
                                            "library_dir": str(probe.path),
                                            "vault_id": vault_id,
                                            "configured_at": now,
                                        }
                                    ),
                                )
                            )
                        row = await session.get(StorageMigration, migration_id)
                        row.status = "succeeded"
                        row.target_vault_id = vault_id
                        row.switched_at = row.finished_at = row.updated_at = now
                        row.current_stage = None
                        if row.mode == "migrate":
                            row.cleanup_status = "pending"
                        expired = await self.importer.expire_directory_previews(session)
                except (Exception, asyncio.CancelledError) as exc:
                    if not committed:
                        raise
                    logger.warning("Storage switch finished with an error (%s)", type(exc).__name__)

            for publish in (
                lambda: self._publish_migration(row),
                lambda: self.importer.publish_storage_expirations(expired),
            ):
                try:
                    publish()
                except (Exception, asyncio.CancelledError) as exc:
                    logger.warning("Storage switch event failed (%s)", type(exc).__name__)
            return row

        # Cancellation must not interrupt SQLite commit and the corresponding state update.
        task = asyncio.create_task(commit())
        while True:
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                if task.done():
                    return task.result()

    async def _notify_migration(self, row: StorageMigration) -> None:
        level = "warning" if row.status == "failed" else "info"
        await self.notifier.notify(
            level,
            "system",
            f"STORAGE_MIGRATION_{row.status.upper()}",
            f"Archive storage operation {row.status}",
            detail={"migration_id": row.id, "status": row.status},
        )

    async def _archive_inventory(self) -> tuple[dict[str, dict[str, str | None]], list[str]]:
        async with self.db.read_session() as session:
            works = list(await session.scalars(select(Work).order_by(Work.id)))
            assets = list(
                await session.scalars(select(MediaAsset).where(MediaAsset.status == "ready"))
            )
            covers = list(
                await session.scalars(
                    select(Collection.cover_rel_path).where(Collection.cover_rel_path.is_not(None))
                )
            )
        by_id = {}
        expected = {}
        for work in works:
            directory = work.storage_rel_dir
            validate_work_directory(directory, work.aweme_id)
            by_id[work.id] = directory
            files = expected[directory] = {}
            if work.archive_status == "archived":
                files[f"{directory}/meta.json"] = None
            for present, name, digest in (
                (work.has_raw_initial, "raw_initial.json", None),
                (work.has_raw_latest, "raw_latest.json", work.raw_latest_sha256),
                (work.has_import_source, "import_source.json", None),
            ):
                if present:
                    files[f"{directory}/{name}"] = digest
        for asset in assets:
            directory = by_id[asset.work_id]
            if not asset.rel_path.startswith(f"{directory}/"):
                raise StoragePathError(
                    "UNSAFE_SOURCE_ENTRY", "An asset path is outside its work directory"
                )
            relative_parts(asset.rel_path)
            expected[directory][asset.rel_path] = asset.sha256
        known = {rel for files in expected.values() for rel in files}
        return expected, list(dict.fromkeys(rel for rel in covers if rel not in known))

    async def _prepare_target(
        self, probe: StorageProbe, *, default: bool = False
    ) -> tuple[StorageProbe, tuple[int, int]]:
        restrictions = self._target_restrictions(probe.path, default=default)

        def prepare() -> tuple[StorageProbe, tuple[int, int]]:
            validate_storage_path(probe.path, **restrictions)
            identity = prepare_target(probe.path)
            prepared = probe_storage_path(probe.path, inspect_contents=False, **restrictions)
            return prepared, identity

        prepared, identity = await self.storage.run_probe(prepare)
        if not prepared.writable:
            raise _safe_error(
                "STORAGE_TARGET_NOT_WRITABLE", "Target archive is unavailable for writing"
            )
        if prepared.marker != probe.marker:
            raise _safe_error("STORAGE_IDENTITY_MISMATCH", "Target archive identity changed")
        return prepared, identity

    async def _finalize_target(
        self, probe: StorageProbe, identity: tuple[int, int], vault_id: str | None
    ) -> str:
        def verify_and_mark() -> str:
            with open_storage_directory(probe.path) as fd:
                if physical_identity(os.fstat(fd)) != identity:
                    raise StoragePathError("STORAGE_VOLUME_DETACHED", "Target archive changed")
                marker = read_vault_marker(probe.path)
                if marker != probe.marker:
                    raise StoragePathError(
                        "STORAGE_IDENTITY_MISMATCH", "Target archive identity changed"
                    )
                return (marker or write_vault_marker_once(probe.path, vault_id)).vault_id

        return await self.storage.run_probe(verify_and_mark)

    async def _run_migration(
        self, row: StorageMigration, probe: StorageProbe, cancel: Event
    ) -> None:
        migration_id = row.id
        source, target = Path(row.source_path), probe.path
        manifest_path = self.settings.data_dir / "storage_migrations" / f"mig_{migration_id}.jsonl"
        failures: list[dict[str, str]] = []
        metrics: Counter = Counter()
        unsafe_source = False
        manifest_created = False

        def record_failure(code: str, rel: str | None, message: str) -> None:
            nonlocal unsafe_source
            unsafe_source |= code == "UNSAFE_SOURCE_ENTRY"
            if len(failures) <= 200:
                failures.append(_failure(code, rel, message))

        def failure_fields() -> dict[str, Any]:
            return {
                "failures_json": json.dumps(failures[:200]),
                "failures_truncated": int(len(failures) > 200),
            }

        def publish_progress() -> None:
            self.bus.storage_migration_progress(
                {
                    "id": migration_id,
                    "current_stage": "copying",
                    "cancel_requested": cancel.is_set(),
                    "files_total": len(entries),
                    "bytes_total": bytes_total,
                    **{
                        key: metrics[key]
                        for key in (
                            "files_copied", "files_skipped", "files_failed", "bytes_copied",
                            "bytes_skipped", "bytes_verified", "works_processed", "works_copied",
                            "works_skipped", "works_failed",
                        )
                    },
                }
            )

        try:
            probe, target_identity = await self._prepare_target(probe)
            await self._update(migration_id, current_stage="scanning")
            expected, covers = await self._archive_inventory()
            async with AsyncExitStack() as resources:
                descriptors = ExitStack()
                resources.push_async_callback(run_file_io, descriptors.close)

                def open_archives() -> tuple[int, int, int, int]:
                    check_separate_roots(target, current_dir=source)
                    source_fd = descriptors.enter_context(open_storage_directory(source))
                    target_fd = descriptors.enter_context(open_storage_directory(target))
                    if physical_identity(os.fstat(target_fd)) != target_identity:
                        raise _safe_error("STORAGE_VOLUME_DETACHED", "Target archive changed")
                    staging = descriptors.enter_context(staging_directory(target_fd))
                    source_identity = physical_identity(os.fstat(source_fd))
                    if source_identity == target_identity:
                        raise _safe_error("STORAGE_PATH_CONFLICT", "Storage directories overlap")
                    same_fs = int(source_identity[0] == target_identity[0])
                    return source_fd, target_fd, staging, same_fs

                source_fd, target_fd, staging, same_filesystem = await run_file_io(open_archives)
                source_marker = await self.storage.run_probe(lambda: read_vault_marker(source))
                if self.storage.vault_id and (
                    source_marker is None or source_marker.vault_id != self.storage.vault_id
                ):
                    raise _safe_error("STORAGE_VOLUME_DETACHED", "Source archive changed")
                groups, orphan_count = await run_file_io(
                    scan_source, source_fd, expected, covers, cancel, record_failure
                )
                entries = [entry for files in groups.values() for entry in files]
                if failures and (not row.allow_missing_source_files or unsafe_source):
                    raise _safe_error(
                        failures[0]["code"], "Archive source inventory is incomplete or unsafe"
                    )
                bytes_total = sum(entry.size for entry in entries)
                if probe.max_file_bytes is not None and any(
                    entry.size > probe.max_file_bytes for entry in entries
                ):
                    raise _safe_error(
                        "STORAGE_TARGET_FILE_TOO_LARGE",
                        "An archive file exceeds the target filesystem limit",
                    )
                required = await run_file_io(bytes_to_copy, target_fd, entries, cancel)
                free = await self.storage.run_probe(
                    lambda: target_available_bytes(target, target_identity)
                )
                reserve = self.coordinator.settings.current.min_free_disk_mb * 1024 * 1024
                if free < required + reserve:
                    raise _safe_error("DISK_SPACE_LOW", "Insufficient archive space")

                await self._update(
                    migration_id,
                    current_stage="copying",
                    same_filesystem=same_filesystem,
                    works_total=len(groups) - int("" in groups),
                    orphan_works_count=orphan_count,
                    files_total=len(entries),
                    bytes_total=bytes_total,
                    **failure_fields(),
                )
                manifest = await run_file_io(
                    descriptors.enter_context, open_manifest(manifest_path, create=True)
                )
                manifest_created = True
                for directory, files in groups.items():
                    copied = failed = False
                    if directory and not files:
                        check_canceled(cancel)
                        await run_file_io(create_archive_directory, target_fd, directory)
                    for index, entry in enumerate(files, start=1):
                        check_canceled(cancel)
                        try:
                            digest, created = await run_file_io(
                                copy_file,
                                source_fd,
                                target_fd,
                                staging,
                                entry,
                                migration_id=migration_id,
                                hardlink=bool(probe.supports_hardlink),
                                verify_readback=bool(row.verify_readback),
                                cancel=cancel,
                            )
                            await run_file_io(append_manifest, manifest, entry, digest)
                        except (StoragePathError, OSError) as exc:
                            if isinstance(exc, StoragePathError):
                                code, message = exc.code, str(exc)
                            elif exc.errno in SPACE_ERRORS:
                                code, message = "DISK_SPACE_LOW", "Insufficient archive space"
                            else:
                                code, message = "COPY_FAILED", "Archive file could not be copied"
                            record_failure(code, entry.rel, message)
                            metrics["files_failed"] += 1
                            failed = True
                            if row.conflict_policy == "abort" or code != "TARGET_FILE_CONFLICT":
                                if directory:
                                    metrics["works_processed"] += 1
                                    metrics["works_failed"] += 1
                                raise _safe_error(code, message) from None
                        else:
                            outcome = "copied" if created else "skipped"
                            metrics[f"files_{outcome}"] += 1
                            metrics[f"bytes_{outcome}"] += entry.size
                            if row.verify_readback or not created:
                                metrics["bytes_verified"] += entry.size
                            copied |= created
                        if index < len(files):
                            publish_progress()
                    if directory:
                        metrics["works_processed"] += 1
                        metrics[
                            "works_failed"
                            if failed
                            else "works_copied"
                            if copied
                            else "works_skipped"
                        ] += 1
                    publish_progress()
                manifest_sha = await run_file_io(seal_manifest, manifest)
            if metrics["files_failed"]:
                raise _safe_error("TARGET_FILE_CONFLICT", "Target archive has conflicting files")
            async with self._operation_lock:
                check_canceled(cancel)
                await self._update(
                    migration_id,
                    current_stage="switching",
                    status="switching",
                    manifest_rel_name=manifest_path.name,
                    manifest_sha256=manifest_sha,
                    **metrics,
                    **failure_fields(),
                )
            vault_id = await self._finalize_target(probe, target_identity, self.storage.vault_id)
            row = await self._switch_commit(migration_id, probe, vault_id)
        except (
            MigrationCanceled,
            AppError,
            StoragePathError,
            OSError,
            TimeoutError,
            ValueError,
        ) as exc:
            if isinstance(exc, MigrationCanceled):
                code, message = "USER_CANCELED", "Migration canceled"
            elif isinstance(exc, AppError):
                code, message = exc.code, exc.message
            elif isinstance(exc, StoragePathError):
                code, message = exc.code, str(exc)
            elif isinstance(exc, OSError) and exc.errno in SPACE_ERRORS:
                code, message = "DISK_SPACE_LOW", "Insufficient archive space"
            else:
                code, message = "STORAGE_MIGRATION_FAILED", "Archive migration could not finish"
            row = await self._update(
                migration_id,
                status="canceled" if isinstance(exc, MigrationCanceled) else "failed",
                error_code=code,
                error_message=message,
                finished_at=utc_now(),
                current_stage=None,
                manifest_rel_name=None,
                manifest_sha256=None,
                **metrics,
                **failure_fields(),
            )
            with suppress(OSError, TimeoutError):
                await self.storage.run_probe(lambda: remove_migration_parts(target, migration_id))
            if manifest_created:
                with suppress(OSError, TimeoutError):
                    await self.storage.run_probe(lambda: remove_manifest(manifest_path))
        except Exception as exc:
            logger.error("Storage migration failed (%s)", type(exc).__name__)
            row = await self._update(
                migration_id,
                status="failed",
                error_code="INTERNAL_ERROR",
                error_message="Storage migration failed",
                finished_at=utc_now(),
                current_stage=None,
                **metrics,
                **failure_fields(),
            )
        finally:
            self._unfreeze()
            self._cancel.pop(migration_id, None)
            if row.status != "succeeded":
                self._tasks.pop(migration_id, None)

        if row.status == "succeeded":
            try:
                await self._online_initialization()
                if row.source_policy == "delete_source":
                    try:
                        async with self._operation_lock:
                            if not self._closing:
                                await self._queue_cleanup(row.id)
                    except AppError as exc:
                        await self._update(
                            row.id, cleanup_status="failed", cleanup_error_message=exc.message
                        )
                await self._notify_migration(row)
            finally:
                self._tasks.pop(migration_id, None)
        else:
            await self._notify_migration(row)

    async def switch_location(
        self,
        target_path: str | Path,
        *,
        confirm_non_empty: bool = False,
        confirm_mismatch: bool = False,
        discard_staged_uploads: bool = False,
        default: bool = False,
    ) -> dict[str, Any]:
        async with self._operation_lock:
            self._ensure_idle()
            if default and self.storage.source == "env_default" and self.storage.is_online:
                return {"storage": await self.get_status(), "migration": None}
            probe = await self._admit_target(
                target_path,
                switching=True,
                default=default,
                confirm_non_empty=confirm_non_empty,
                confirm_mismatch=confirm_mismatch,
            )
            if probe.path == self.storage.configured_dir:
                # A stale DB override can resolve to the trusted default path.
                await self._freeze(discard_staged_uploads)
                try:
                    probe, identity = await self._prepare_target(probe, default=default)
                    await self._finalize_target(probe, identity, self.storage.vault_id)
                    async with self.db.write_transaction() as session:
                        await session.execute(
                            delete(AppSetting).where(AppSetting.key == STORAGE_CONFIG_KEY)
                        )
                        expired = await self.importer.expire_directory_previews(session)
                    await self.storage.initialize_from_db(self.db)
                    self.importer.publish_storage_expirations(expired)
                finally:
                    self._unfreeze()
                await self._online_initialization()
                return {"storage": await self.get_status(), "migration": None}

            row = await self._begin(
                mode="switch_only",
                target=probe.path,
                source_policy="keep_source",
                conflict_policy="abort",
                verify_readback=True,
                allow_missing_source_files=False,
                discard_staged_uploads=discard_staged_uploads,
            )
            try:
                probe, identity = await self._prepare_target(probe, default=default)
                await self._update(row.id, status="switching", current_stage="switching")
                vault_id = await self._finalize_target(probe, identity, self.storage.vault_id)
                row = await self._switch_commit(row.id, probe, vault_id, default=default)
            except (Exception, asyncio.CancelledError) as exc:
                code = (
                    exc.code
                    if isinstance(exc, (AppError, StoragePathError))
                    else "STORAGE_SWITCH_FAILED"
                )
                await self._update(
                    row.id,
                    status="failed",
                    current_stage=None,
                    error_code=code,
                    error_message="Archive storage switch failed",
                    finished_at=utc_now(),
                )
                if isinstance(exc, (StoragePathError, OSError, TimeoutError)):
                    raise _safe_error(code, "Archive storage switch failed") from None
                raise
            finally:
                self._unfreeze()
            await self._online_initialization()
            await self._notify_migration(row)
            return {"storage": await self.get_status(), "migration": self._view(row)}

    async def reset_to_default(self, **options: Any) -> dict[str, Any]:
        return await self.switch_location(self.settings.library_dir, default=True, **options)

    async def cancel(self, migration_id: int) -> dict[str, Any]:
        if (await self._load_row(migration_id)).status == "switching":
            raise _safe_error("STORAGE_MIGRATION_SWITCHING", "Migration is already switching")
        async with self._operation_lock:
            row = await self._load_row(migration_id)
            if row.status == "switching":
                raise _safe_error("STORAGE_MIGRATION_SWITCHING", "Migration is already switching")
            cancel = self._cancel.get(migration_id) if row.status == "running" else None
            if row.cleanup_status == "running":
                cancel = self._cleanup_cancel.get(migration_id)
            if cancel is not None and not cancel.is_set():
                cancel.set()
                self._publish_migration(row)
            return self._view(row)

    async def start_cleanup_source(
        self, migration_id: int, confirm_source_path: str
    ) -> dict[str, Any]:
        async with self._operation_lock:
            row = await self._load_row(migration_id)
            if row.mode != "migrate" or row.status != "succeeded":
                raise _safe_error(
                    "STORAGE_CLEANUP_SUPERSEDED", "Source cleanup is no longer available"
                )
            if confirm_source_path != row.source_path:
                raise _safe_error(
                    "STORAGE_CLEANUP_ACTIVE_SOURCE", "Source path confirmation does not match"
                )
            if row.cleanup_status == "succeeded":
                return self._view(row)
            self._ensure_idle()
            return self._view(await self._queue_cleanup(row.id))

    async def _queue_cleanup(self, migration_id: int) -> StorageMigration:
        row = await self._load_row(migration_id)
        if Path(row.target_path) != self.storage.configured_dir or not self.storage.is_readable:
            raise _safe_error(
                "STORAGE_CLEANUP_SUPERSEDED", "Migration is no longer the active archive"
            )
        if row.manifest_rel_name != f"mig_{row.id}.jsonl" or not row.manifest_sha256:
            raise _safe_error("STORAGE_MANIFEST_INVALID", "Migration manifest is unavailable")
        manifest = self.settings.data_dir / "storage_migrations" / row.manifest_rel_name

        def check_manifest() -> None:
            with open_manifest(manifest):
                pass

        try:
            await self.storage.run_probe(check_manifest)
        except (OSError, TimeoutError):
            raise _safe_error("STORAGE_MANIFEST_INVALID", "Migration manifest is unavailable") from None
        cancel = self._cleanup_cancel[migration_id] = Event()
        try:
            row = await self._update(
                migration_id,
                cleanup_status="running",
                cleanup_started_at=utc_now(),
                cleanup_finished_at=None,
                cleanup_error_message=None,
                cleanup_files_skipped=0,
                cleanup_files_failed=0,
                cleanup_failures_json="[]",
            )
        except BaseException:
            self._cleanup_cancel.pop(migration_id, None)
            raise
        self._cleanup_tasks[migration_id] = asyncio.create_task(
            self._run_cleanup(row, manifest, cancel)
        )
        return row

    async def _run_cleanup(self, row: StorageMigration, manifest: Path, cancel: Event) -> None:
        deleted = skipped = failed = freed = processed = 0
        failures = []
        error = None
        interrupted = False
        last_progress_at = float("-inf")
        source_root, target_root = Path(row.source_path), Path(row.target_path)

        def counts() -> dict[str, int]:
            return {
                "cleanup_files_deleted": row.cleanup_files_deleted + deleted,
                "cleanup_files_skipped": skipped,
                "cleanup_files_failed": failed,
                "cleanup_bytes_freed": row.cleanup_bytes_freed + freed,
            }

        try:
            if not await self.storage.wait_reads_drained(source_root, timeout=5.0):
                raise _safe_error("STORAGE_CLEANUP_BUSY", "Archive reads did not drain")
            async with AsyncExitStack() as resources:
                descriptors = ExitStack()
                resources.push_async_callback(run_file_io, descriptors.close)

                def open_archives() -> tuple[int, int]:
                    check_separate_roots(source_root, current_dir=target_root)
                    source = descriptors.enter_context(open_storage_directory(source_root))
                    target = descriptors.enter_context(open_storage_directory(target_root))
                    marker = read_vault_marker(target_root)
                    if (
                        marker is None
                        or marker.vault_id != row.target_vault_id
                        or physical_identity(os.fstat(source)) == physical_identity(os.fstat(target))
                    ):
                        raise _safe_error("STORAGE_CLEANUP_SUPERSEDED", "Archive storage changed")
                    return source, target

                source, target = await run_file_io(open_archives)
                entries = await run_file_io(verified_manifest, manifest, row.manifest_sha256, cancel)
                for entry in entries:
                    check_canceled(cancel)
                    try:
                        outcome = await run_file_io(cleanup_file, source, target, entry, cancel)
                    except OSError:
                        outcome = "failed"
                    processed += 1
                    if outcome == "deleted":
                        deleted += 1
                        freed += entry.size
                    elif outcome == "skipped":
                        skipped += 1
                        if len(failures) < 200:
                            failures.append(
                                _failure(
                                    "CLEANUP_FILE_CHANGED",
                                    entry.rel,
                                    "Archive copy differs or is missing",
                                )
                            )
                    elif outcome == "failed":
                        failed += 1
                        if len(failures) < 200:
                            failures.append(
                                _failure(
                                    "CLEANUP_FAILED", entry.rel, "Source file could not be cleaned"
                                )
                            )
                    now = _now()
                    if outcome != "absent" and now - last_progress_at >= 1.0:
                        await self._update(row.id, **counts())
                        last_progress_at = now
        except MigrationCanceled:
            interrupted = True
        except (AppError, StoragePathError, OSError, TimeoutError) as exc:
            error = (
                str(exc)
                if isinstance(exc, (AppError, StoragePathError))
                else "Source cleanup interrupted or unavailable"
            )
        except Exception as exc:
            logger.error("Storage cleanup failed (%s)", type(exc).__name__)
            error = "Source cleanup failed"
        try:
            if interrupted:
                status = "interrupted"
            elif error and not processed:
                status = "failed"
            else:
                status = "partial" if failed or skipped or error else "succeeded"
            row = await self._update(
                row.id,
                cleanup_status=status,
                **counts(),
                cleanup_failures_json=json.dumps(failures),
                cleanup_error_message=error,
                cleanup_finished_at=utc_now(),
            )
            if status == "succeeded":
                await run_file_io(remove_manifest, manifest)
            await self.notifier.notify(
                "info" if status == "succeeded" else "warning",
                "system",
                f"STORAGE_CLEANUP_{status.upper()}",
                "Archive source cleanup finished",
                detail={"migration_id": row.id, "cleanup_status": status},
            )
        finally:
            self._cleanup_cancel.pop(row.id, None)
            self._cleanup_tasks.pop(row.id, None)

    async def list_migrations(self, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        async with self.db.read_session() as session:
            total = await session.scalar(select(func.count()).select_from(StorageMigration)) or 0
            rows = list(
                await session.scalars(
                    select(StorageMigration)
                    .order_by(StorageMigration.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
        return {
            "items": [self._view(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def get_migration(self, migration_id: int) -> dict[str, Any]:
        row = await self._load_row(migration_id)
        return self._view(row)

    async def recover_on_startup(self) -> None:
        async with self.db.write_transaction() as session:
            rows = list(
                await session.scalars(
                    select(StorageMigration).where(
                        StorageMigration.status.in_(("running", "switching"))
                    )
                )
            )
            cleanups = list(
                await session.scalars(
                    select(StorageMigration).where(StorageMigration.cleanup_status == "running")
                )
            )
            for row in rows:
                row.status = "interrupted"
                row.error_code = "STARTUP_RECOVERY"
                row.error_message = "Migration interrupted by restart"
                row.finished_at = utc_now()
                row.current_stage = None
                row.manifest_rel_name = row.manifest_sha256 = None
                row.updated_at = row.finished_at
            for row in cleanups:
                row.cleanup_status = "interrupted"
                row.cleanup_error_message = "Cleanup interrupted by restart"
                row.cleanup_finished_at = row.updated_at = utc_now()

        def discard_parts(target: Path, migration_id: int) -> None:
            manifest = self.settings.data_dir / "storage_migrations" / f"mig_{migration_id}.jsonl"
            with suppress(OSError):
                remove_manifest(manifest)
            remove_migration_parts(target, migration_id)

        for row in rows:
            with suppress(OSError, TimeoutError):
                await self.storage.run_probe(
                    lambda target=Path(row.target_path), migration_id=row.id: discard_parts(
                        target, migration_id
                    )
                )
        for row in rows + cleanups:
            await self.notifier.notify(
                "warning",
                "system",
                "STORAGE_MIGRATION_INTERRUPTED",
                "Storage operation interrupted",
                detail={"migration_id": row.id},
            )

    async def close(self) -> None:
        async with self._operation_lock:
            self._closing = True
            for event in (*self._cancel.values(), *self._cleanup_cancel.values()):
                event.set()
            tasks = [*self._tasks.values(), *self._cleanup_tasks.values()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

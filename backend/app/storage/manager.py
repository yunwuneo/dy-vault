"""Runtime library identity, health and read leases."""

import asyncio
import errno
import json
import logging
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from typing import Literal, TypeVar

from app.api.errors import AppError
from app.config import Settings
from app.db.models import AppSetting, utc_now
from app.db.session import DatabaseManager
from app.storage.layout import LibraryLayout
from app.storage.paths import (
    StoragePathError,
    StorageProbe,
    normalize_vault_id,
    probe_storage_path,
    read_vault_marker,
)

STORAGE_CONFIG_KEY = "_storage_config"
STORAGE_IO_ERRORS = frozenset({errno.EIO, errno.EROFS, errno.ESTALE, errno.ENODEV, errno.ENXIO})
StorageHealth = Literal["online", "read_only", "offline"]
StorageSource = Literal["env_default", "database"]
T = TypeVar("T")
logger = logging.getLogger(__name__)


class StorageUnavailableError(AppError):
    def __init__(self, code: Literal["STORAGE_OFFLINE", "STORAGE_READ_ONLY"] = "STORAGE_OFFLINE"):
        message = (
            "Archive storage is read-only" if code == "STORAGE_READ_ONLY" else "Archive storage is offline"
        )
        super().__init__(503, code, message)


class StorageWriteFrozenError(AppError):
    def __init__(self):
        super().__init__(409, "STORAGE_MIGRATION_ACTIVE", "Archive storage writes are paused for migration")


class StorageManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.default_dir = settings.library_dir
        self.configured_dir = self.default_dir
        self._configured_value: str | Path = self.default_dir
        self.source: StorageSource = "env_default"
        self.vault_id: str | None = None
        self._layout: LibraryLayout | None = None
        self.health_status: StorageHealth = "offline"
        self.health_code: str | None = "STORAGE_OFFLINE"
        self.health_message: str | None = "Archive storage is offline"
        self.fs_type: str | None = None
        self.mount_point: str | None = None
        self.is_network_fs: bool | None = None
        self.supports_hardlink: bool | None = None
        self.checked_at = utc_now()
        self.write_frozen = False
        self.freeze_reason: str | None = None
        self.state_lock = asyncio.Lock()
        self._probe_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="storage-probe")
        self._probe_slots = asyncio.Semaphore(2)
        self._reads: dict[Path, tuple[int, asyncio.Event]] = {}
        self._health_callbacks: list[Callable[[StorageManager], None]] = []
        self._generation = 0
        self._last_io_recheck = float("-inf")
        self._io_recheck: asyncio.Task[None] | None = None
        self._identity_checks: dict[tuple[Path, int], asyncio.Task[None]] = {}
        self._closed = False
        self._invalid_config = False

    @classmethod
    def from_layout(cls, layout: LibraryLayout) -> "StorageManager":
        manager = cls(Settings.model_construct(library_dir=layout.root, import_dir=None))
        manager._set_health("online", None, None, layout=layout)
        return manager

    def close(self) -> None:
        self._closed = True
        for task in self._identity_checks.values():
            task.cancel()
        if self._io_recheck is not None:
            self._io_recheck.cancel()
        self._probe_executor.shutdown(wait=False, cancel_futures=True)

    async def aclose(self) -> None:
        tasks = list(self._identity_checks.values())
        if self._io_recheck is not None:
            tasks.append(self._io_recheck)
        self.close()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def run_probe(self, fn: Callable[[], T], timeout: float = 5.0) -> T:
        # A timed-out OS call may still be blocked. Keep its slot until the thread returns.
        async with asyncio.timeout(timeout):
            await self._probe_slots.acquire()
            try:
                future = asyncio.get_running_loop().run_in_executor(self._probe_executor, fn)
            except BaseException:
                self._probe_slots.release()
                raise

            def release(completed: asyncio.Future) -> None:
                self._probe_slots.release()
                if not completed.cancelled():
                    completed.exception()

            future.add_done_callback(release)
            return await asyncio.shield(future)

    async def initialize_from_db(self, db: DatabaseManager) -> None:
        async with self.state_lock:
            async with db.read_session() as session:
                setting = await session.get(AppSetting, STORAGE_CONFIG_KEY)

            self._generation += 1
            self._invalid_config = False
            self.configured_dir = self.default_dir
            self._configured_value = self.default_dir
            self.source = "env_default"
            self.vault_id = None
            if setting is not None:
                self.source = "database"
                try:
                    config = json.loads(setting.value_json)
                    if (
                        not isinstance(config, dict)
                        or type(config.get("schema_version")) is not int
                        or config["schema_version"] != 1
                        or not isinstance(config.get("library_dir"), str)
                        or not isinstance(config.get("vault_id"), str)
                    ):
                        raise ValueError
                    self._configured_value = config["library_dir"]
                    self.configured_dir = Path(self._configured_value)
                    self.vault_id = normalize_vault_id(config["vault_id"])
                except (ValueError, RecursionError):
                    self._invalid_config = True
                    self._set_health("offline", "STORAGE_OFFLINE", "Storage configuration is invalid")
                    return
                # Validate the raw DB value before Path can discard dot components.
            await self._reload(self._configured_value)

    async def _reload(self, path: str | Path) -> None:
        generation = self._generation
        expected_id = self.vault_id
        settings = self._settings
        restrictions = (
            {
                "allowed_roots": settings.storage_allowed_roots,
                "data_dir": settings.data_dir,
                "import_dir": settings.import_dir,
                "frontend_dist_dir": settings.frontend_dist_dir,
            }
            if self.source == "database" else {}
        )

        def inspect() -> tuple[StorageProbe, LibraryLayout | None]:
            probe = probe_storage_path(
                path, expected_vault_id=expected_id, initialize=True, inspect_contents=False,
                **restrictions,
            )
            return probe, LibraryLayout(probe.path) if probe.exists else None

        try:
            probe, layout = await self.run_probe(inspect)
        except (StoragePathError, OSError, TimeoutError) as exc:
            if generation == self._generation:
                code = exc.code if isinstance(exc, StoragePathError) else "STORAGE_OFFLINE"
                message = str(exc) if isinstance(exc, StoragePathError) else "Archive storage is inaccessible"
                self._set_health("offline", code, message)
            return

        if generation != self._generation:
            return
        self.configured_dir = probe.path
        if probe.marker is not None:
            self.vault_id = probe.marker.vault_id
        if layout is None:
            self._set_health("offline", "STORAGE_OFFLINE", "Archive storage is missing", probe=probe)
        elif not probe.writable:
            self._set_health(
                "read_only", "STORAGE_READ_ONLY", "Archive storage is read-only", layout, probe,
            )
        else:
            self._set_health("online", None, None, layout, probe)

    def _set_health(
        self,
        status: StorageHealth,
        code: str | None,
        message: str | None,
        layout: LibraryLayout | None = None,
        probe: StorageProbe | None = None,
    ) -> None:
        changed = (status, code, layout) != (self.health_status, self.health_code, self._layout)
        self._layout = layout
        self.health_status = status
        self.health_code = code
        self.health_message = message
        self.fs_type = probe.fs_type if probe else None
        self.mount_point = str(probe.mount_point) if probe and probe.mount_point else None
        self.is_network_fs = probe.is_network_fs if probe else None
        self.supports_hardlink = probe.supports_hardlink if probe else None
        self.checked_at = utc_now()
        if changed:
            for callback in self._health_callbacks:
                try:
                    callback(self)
                except (Exception, asyncio.CancelledError) as exc:
                    logger.warning("Storage health callback failed (%s)", type(exc).__name__)

    def register_health_callback(self, callback: Callable[["StorageManager"], None]) -> None:
        self._health_callbacks.append(callback)

    @property
    def layout_generation(self) -> int:
        return self._generation

    @property
    def layout(self) -> LibraryLayout:
        return self.require_readable_layout()

    @property
    def is_online(self) -> bool:
        return self.health_status == "online"

    @property
    def is_readable(self) -> bool:
        return self.health_status in {"online", "read_only"}

    @property
    def is_writable(self) -> bool:
        return self.is_online and not self.write_frozen

    def require_readable_layout(self) -> LibraryLayout:
        if self._layout is None or not self.is_readable:
            raise StorageUnavailableError()
        return self._layout

    def require_writable_layout(self) -> LibraryLayout:
        if self.write_frozen:
            raise StorageWriteFrozenError()
        layout = self.require_readable_layout()
        if not self.is_online:
            raise StorageUnavailableError("STORAGE_READ_ONLY")
        return layout

    async def _verify_identity(self, layout: LibraryLayout) -> None:
        expected_id = self.vault_id
        if expected_id is None:
            return
        key = layout.root, self._generation
        task = self._identity_checks.get(key)
        if task is None or task.done():
            task = asyncio.create_task(self._check_identity(*key, expected_id))
            self._identity_checks[key] = task

            def finished(done: asyncio.Task[None]) -> None:
                if self._identity_checks.get(key) is done:
                    del self._identity_checks[key]
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(finished)
        await asyncio.shield(task)

    async def _check_identity(self, root: Path, generation: int, expected_id: str) -> None:
        # Some disconnects leave an ordinary directory at the mount point without an I/O error.
        try:
            marker = await self.run_probe(lambda: read_vault_marker(root))
            if marker is None:
                raise StoragePathError("STORAGE_VOLUME_DETACHED", "Storage marker is missing")
            if marker.vault_id != expected_id:
                raise StoragePathError("STORAGE_IDENTITY_MISMATCH", "Storage identity differs")
        except (StoragePathError, OSError, TimeoutError) as exc:
            if generation == self._generation and self.configured_dir == root:
                self._generation += 1
                code = exc.code if isinstance(exc, StoragePathError) else "STORAGE_OFFLINE"
                message = str(exc) if isinstance(exc, StoragePathError) else "Archive storage is inaccessible"
                self._set_health("offline", code, message)
            raise StorageUnavailableError() from None

    async def verify_writable_layout(self, layout: LibraryLayout) -> None:
        if self.require_writable_layout() != layout:
            raise StorageWriteFrozenError()
        await self._verify_identity(layout)
        if self.require_writable_layout() != layout:
            raise StorageWriteFrozenError()

    @asynccontextmanager
    async def track_read(self) -> AsyncIterator[LibraryLayout]:
        layout = self.require_readable_layout()
        count, drained = self._reads.get(layout.root, (0, None))
        if drained is None:
            drained = asyncio.Event()
        self._reads[layout.root] = count + 1, drained
        try:
            await self._verify_identity(layout)
            yield layout
        finally:
            count, drained = self._reads[layout.root]
            if count == 1:
                del self._reads[layout.root]
                drained.set()
            else:
                self._reads[layout.root] = count - 1, drained

    async def wait_reads_drained(self, old_root: Path, timeout: float = 5.0) -> bool:
        read = self._reads.get(old_root)
        if read is None:
            return True
        try:
            async with asyncio.timeout(timeout):
                await read[1].wait()
            return True
        except TimeoutError:
            return False

    def apply_switched_layout(
        self, layout: LibraryLayout, vault_id: str, *, probe: StorageProbe | None = None,
        source: StorageSource = "database",
    ) -> None:
        self.vault_id = normalize_vault_id(vault_id)
        self._generation += 1
        self._last_io_recheck = float("-inf")
        self._invalid_config = False
        self.source = source
        self.configured_dir = layout.root
        self._configured_value = layout.root
        self._set_health("online", None, None, layout, probe)

    async def recheck_health(self) -> StorageHealth:
        async with self.state_lock:
            if not self._invalid_config:
                await self._reload(self._configured_value)
        return self.health_status

    def schedule_io_recheck(
        self, exc: OSError, *, root: Path | None = None,
    ) -> asyncio.Task[None] | None:
        if (
            self._closed
            or exc.errno not in STORAGE_IO_ERRORS
            or root is not None and root != self.configured_dir
        ):
            return None
        if self._io_recheck is not None and not self._io_recheck.done():
            return self._io_recheck
        now = monotonic()
        if now - self._last_io_recheck < 1.0:
            return None
        self._last_io_recheck = now
        generation = self._generation

        async def recheck() -> None:
            async with self.state_lock:
                if generation == self._generation and not self._invalid_config:
                    await self._reload(self._configured_value)

        def finished(task: asyncio.Task[None]) -> None:
            if not task.cancelled() and (error := task.exception()) is not None:
                logger.warning("Storage health recheck failed (%s)", type(error).__name__)

        self._io_recheck = asyncio.create_task(recheck())
        self._io_recheck.add_done_callback(finished)
        return self._io_recheck

    async def report_io_error(self, exc: OSError, *, root: Path | None = None) -> None:
        if (task := self.schedule_io_recheck(exc, root=root)) is not None:
            await asyncio.shield(task)

"""Application factory for `uvicorn app.main:create_app --factory`."""

import asyncio
import logging
import platform
import sqlite3
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import Receive, Scope, Send

from app import __version__
from app.api.errors import AppError, install_error_handlers
from app.api.v1.auth import LoginLimiter
from app.api.v1.notifications import NotificationRequestMiddleware
from app.api.v1.router import router
from app.api.v1.storage import StorageNoStoreMiddleware
from app.collectors.registry import CollectorRegistry, registry
from app.config import Settings
from app.db.capabilities import assert_sqlite_capabilities
from app.db.migrations import upgrade_database
from app.db.session import DatabaseManager
from app.importers.service import ImportService
from app.repositories.auth_repo import SqlApiKeyStore, SqlSessionStore
from app.repositories.jobs_repo import (
    JobsRepository,
    compact_duplicate_unacknowledged_events,
    recover_interrupted_tasks_on_startup,
)
from app.repositories.works_repo import WorksRepository
from app.security.auth import compute_password_fingerprint, hash_password, require_authenticated
from app.security.crypto import CredentialCipher, load_or_create_master_key
from app.security.redaction import install_log_redaction
from app.security.url_guard import OutboundUrlPolicy
from app.services.account_service import AccountService
from app.services.creator_service import CreatorService
from app.services.downloader import MediaDownloader
from app.services.event_bus import EventBus
from app.services.ingest_service import IngestService
from app.services.interaction_service import InteractionService
from app.services.media_streaming import MediaStreaming
from app.services.notification_service import NotificationDispatcher
from app.services.notifier import CompositeNotifier, InAppEventNotifier
from app.services.runtime_settings import SettingsStore
from app.services.scheduler import SyncScheduler
from app.services.storage_service import StorageMigrationService
from app.services.sync_coordinator import SyncCoordinator
from app.storage.atomic import cleanup_orphan_part_files, run_file_io
from app.storage.manager import StorageManager, StorageUnavailableError

logger = logging.getLogger("uvicorn.error")


async def _log_ffmpeg_version() -> None:
    process = None
    try:
        async with asyncio.timeout(3):
            process = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await process.communicate()
    except TimeoutError:
        logger.warning("ffmpeg version check timed out")
        return
    except OSError:
        logger.warning("Could not run ffmpeg to check its version")
        return
    finally:
        if process is not None and process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.communicate()

    first_line, _, _ = stdout.partition(b"\n")
    if process.returncode == 0 and first_line:
        logger.info("%s", first_line.decode(errors="replace").strip())
    else:
        logger.warning("ffmpeg version check failed")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    install_log_redaction()
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).setLevel(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    assert_sqlite_capabilities()
    await _log_ffmpeg_version()
    app.state.master_key = load_or_create_master_key(settings.secret_key, settings.data_dir, logger)
    database = DatabaseManager(settings.data_dir / "dy_vault.db")
    try:
        await database.initialize()
        await run_file_io(upgrade_database, database.db_path)
        await recover_interrupted_tasks_on_startup(database)
        compacted_events = await compact_duplicate_unacknowledged_events(database)
        if compacted_events:
            logger.info("Compacted %s duplicate unread system events", compacted_events)
        sessions = SqlSessionStore(database, ttl_days=settings.session_ttl_days)
        await sessions.purge_expired()
        app.state.db_manager = database
        app.state.session_store = sessions
        app.state.api_key_store = SqlApiKeyStore(database)
        if settings.auth_mode == "password":
            password_hash = settings.admin_password_hash
            if password_hash is not None:
                effective_hash = password_hash.get_secret_value()
            else:
                salt = await sessions.password_salt()
                effective_hash = await asyncio.to_thread(
                    hash_password,
                    settings.admin_password.get_secret_value(),
                    salt=salt,
                )
            app.state.password_hash = effective_hash
            app.state.password_fingerprint = compute_password_fingerprint(effective_hash)

        logger.info(
            "ReDou %s started with Python %s, SQLite %s and auth_mode=%s",
            __version__,
            platform.python_version(),
            sqlite3.sqlite_version,
            settings.auth_mode,
        )
        state = app.state
        async with AsyncExitStack() as cleanup:
            event_bus = state.event_bus = EventBus(max_connections=settings.sse_max_connections)
            storage = state.storage_manager = StorageManager(settings)
            cleanup.push_async_callback(storage.aclose)
            await storage.initialize_from_db(database)
            state.library_layout = storage.layout if storage.is_readable else None
            health_notifications: set[asyncio.Task[None]] = set()
            health_notifications_closed = False

            def health_notification_done(task: asyncio.Task[None]) -> None:
                health_notifications.discard(task)
                if not task.cancelled() and (error := task.exception()) is not None:
                    logger.warning("Storage health notification failed (%s)", type(error).__name__)

            async def close_health_notifications() -> None:
                nonlocal health_notifications_closed
                health_notifications_closed = True
                tasks = list(health_notifications)
                for task in tasks:
                    task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)

            def storage_health_changed(manager: StorageManager) -> None:
                state.library_layout = manager.layout if manager.is_readable else None
                event_bus.publish(
                    "storage.location.updated",
                    {
                        "source": manager.source,
                        "health": manager.health_status,
                        "code": manager.health_code,
                        "vault_id": manager.vault_id,
                        "checked_at": manager.checked_at,
                    },
                )
                if (
                    not health_notifications_closed
                    and manager.health_status in {"offline", "read_only"}
                    and manager.health_code is not None
                ):
                    task = asyncio.create_task(
                        state.notifier.notify(
                            "warning",
                            "system",
                            manager.health_code,
                            "Archive storage health changed",
                            detail={"storage_status": manager.health_status},
                        )
                    )
                    health_notifications.add(task)
                    task.add_done_callback(health_notification_done)
                elif not health_notifications_closed and manager.health_status == "online":
                    jobs_repo = getattr(state, "jobs", None)
                    if jobs_repo is not None:
                        task = asyncio.create_task(
                            jobs_repo.acknowledge_matching_events(
                                match_global=True,
                                categories=("system",),
                                codes=(
                                    "STORAGE_OFFLINE",
                                    "STORAGE_READ_ONLY",
                                    "STORAGE_VOLUME_DETACHED",
                                ),
                            )
                        )
                        health_notifications.add(task)
                        task.add_done_callback(health_notification_done)

            works = state.works = WorksRepository(database, storage)
            jobs = state.jobs = JobsRepository(database, works)
            runtime_settings = state.runtime_settings = SettingsStore(database)
            await runtime_settings.load()
            cipher = CredentialCipher(state.master_key)
            dispatcher = state.notification_dispatcher = NotificationDispatcher(
                jobs,
                cipher,
                OutboundUrlPolicy(
                    settings.allow_private_webhooks,
                    tuple(settings.webhook_allowed_hosts),
                ),
                transport=state.notification_transport,
            )
            cleanup.push_async_callback(dispatcher.close)
            dispatcher.start()
            notifier = state.notifier = CompositeNotifier(
                InAppEventNotifier(jobs, event_bus), dispatcher
            )
            cleanup.push_async_callback(close_health_notifications)
            storage.register_health_callback(storage_health_changed)
            accounts = state.accounts = AccountService(
                jobs,
                cipher,
                state.collector_registry,
                runtime_settings,
                event_bus,
                notifier,
            )
            cleanup.push_async_callback(accounts.close)
            downloader = state.downloader = MediaDownloader(
                jobs,
                works,
                runtime_settings,
                event_bus,
                client=state.media_client,
                transport=state.media_transport,
                notifier=notifier,
            )
            cleanup.push_async_callback(downloader.close)
            coordinator = state.coordinator = SyncCoordinator(
                jobs,
                works,
                accounts,
                downloader,
                runtime_settings,
                event_bus,
                notifier,
            )
            scheduler = state.scheduler = SyncScheduler(
                coordinator, sessions, settings.scheduler_interval_seconds
            )
            cleanup.callback(event_bus.shutdown)
            importer = state.importer = ImportService(
                works, settings, runtime_settings, event_bus, notifier
            )
            creators = state.creators = CreatorService(
                works,
                accounts,
                coordinator,
                importer,
                resolver_client=state.resolver_client,
            )
            creators.start()
            coordinator.creator_meta_refresh = creators.refresh_metadata
            importer.creator_meta_refresh = creators.refresh_metadata
            cleanup.push_async_callback(creators.close)
            cleanup.push_async_callback(importer.close)
            await importer.start()
            storage_service = state.storage_service = StorageMigrationService(
                storage,
                database,
                coordinator,
                importer,
                creators,
                downloader,
                event_bus,
                notifier,
                app_state=state,
            )
            scheduler.storage_service = storage_service
            cleanup.push_async_callback(storage_service.close)
            await storage_service.recover_on_startup()
            cleanup.push_async_callback(coordinator.close)
            cleanup.push_async_callback(scheduler.close)
            state.ingest = IngestService(works, accounts, coordinator, client=state.resolver_client)
            state.interactions = InteractionService(works, accounts, runtime_settings, event_bus)
            state.media = MediaStreaming(works)
            state.login_limiter = LoginLimiter()
            state.login_slots = asyncio.Semaphore(2)
            if storage.is_online:
                layout = storage.require_writable_layout()
                try:
                    # The single worker has no live downloads while its lifespan is starting.
                    await storage.run_probe(lambda: cleanup_orphan_part_files(layout.tmp_dir))
                    await importer.ensure_staging_ready()
                    if storage.is_online:
                        await coordinator.start()
                except (OSError, TimeoutError, StorageUnavailableError) as exc:
                    if isinstance(exc, OSError):
                        await storage.report_io_error(exc, root=layout.root)
                    logger.warning("Archive startup preparation failed (%s)", type(exc).__name__)
            # The scheduler probes offline archives before considering any sync or retry.
            if settings.scheduler_enabled:
                scheduler.start()
            yield
    finally:
        await database.close()


def _install_docs(app: FastAPI, settings: Settings) -> None:
    dependencies = [Depends(require_authenticated)] if settings.auth_mode == "password" else []
    cache_control = {"Cache-Control": "no-store"} if dependencies else {}

    @app.get("/api/openapi.json", include_in_schema=False, dependencies=dependencies)
    async def openapi() -> JSONResponse:
        return JSONResponse(app.openapi(), headers=cache_control)

    @app.get("/api/docs", include_in_schema=False, dependencies=dependencies)
    async def swagger(request: Request) -> Response:
        openapi_url = request.scope.get("root_path", "").rstrip("/") + "/api/openapi.json"
        response = get_swagger_ui_html(openapi_url=openapi_url, title="ReDou API")
        response.headers.update(cache_control)
        return response

    @app.get("/api/redoc", include_in_schema=False, dependencies=dependencies)
    async def redoc(request: Request) -> Response:
        openapi_url = request.scope.get("root_path", "").rstrip("/") + "/api/openapi.json"
        response = get_redoc_html(openapi_url=openapi_url, title="ReDou API")
        response.headers.update(cache_control)
        return response


def _safe_static_path(dist_root: Path, path: str) -> Path:
    if "\\" in path or "\x00" in path or any(part in {".", ".."} for part in path.split("/")):
        raise AppError(404, "NOT_FOUND", "Not found")
    try:
        resolved = (dist_root / path).resolve()
        if resolved.is_relative_to(dist_root):
            return resolved
    except (OSError, RuntimeError):
        pass
    raise AppError(404, "NOT_FOUND", "Not found")


def _install_frontend(app: FastAPI, frontend_dist_dir: Path) -> None:
    dist_root = frontend_dist_dir.resolve()
    try:
        index = _safe_static_path(dist_root, "index.html")
    except AppError:
        return
    if not index.is_file():
        return

    not_found = app.router.default

    async def serve_frontend(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"GET", "HEAD"}:
            return await not_found(scope, receive, send)
        path = scope["path"]
        root_path = scope.get("root_path", "")
        if root_path and (path == root_path or path.startswith(root_path + "/")):
            path = path[len(root_path) :]
        path = path.removeprefix("/")
        if path.rstrip("/") in {"api", "health"} or path.startswith(("api/", "health/")):
            return await not_found(scope, receive, send)
        file = _safe_static_path(dist_root, path)
        response = FileResponse(
            file if file.is_file() else _safe_static_path(dist_root, "index.html"),
            headers={"X-Content-Type-Options": "nosniff"},
        )
        await response(scope, receive, send)

    app.router.default = serve_frontend


def create_app(
    settings: Settings | None = None,
    *,
    collectors: CollectorRegistry | None = None,
    media_client: httpx.AsyncClient | None = None,
    media_transport: httpx.AsyncBaseTransport | None = None,
    resolver_client: httpx.AsyncClient | None = None,
    notification_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings if settings is not None else Settings()
    app = FastAPI(
        title="ReDou",
        version=__version__,
        lifespan=_lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        debug=False,
    )
    app.state.settings = settings
    app.state.collector_registry = collectors if collectors is not None else registry
    app.state.media_client = media_client
    app.state.media_transport = media_transport
    app.state.resolver_client = resolver_client
    app.state.notification_transport = notification_transport
    app.state.password_hash = None
    app.state.password_fingerprint = None
    install_error_handlers(app)
    app.add_middleware(NotificationRequestMiddleware)
    app.add_middleware(StorageNoStoreMiddleware)
    app.include_router(router)
    if settings.docs_enabled:
        _install_docs(app, settings)
    if settings.frontend_dist_dir is not None:
        _install_frontend(app, settings.frontend_dist_dir)
    return app

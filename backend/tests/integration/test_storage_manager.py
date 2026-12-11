import asyncio
import errno
import hashlib
import json
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest

from app.config import Settings
from app.db.migrations import upgrade_database
from app.db.models import AppSetting, MediaAsset, Work, utc_now
from app.db.session import DatabaseManager
from app.main import create_app
from app.repositories import works_repo
from app.repositories.works_repo import WorksRepository
from app.storage import manager as manager_module
from app.storage import paths
from app.storage.layout import LibraryLayout
from app.storage.manager import (
    STORAGE_CONFIG_KEY,
    StorageManager,
    StorageUnavailableError,
    StorageWriteFrozenError,
)

API = "/api/v1"


@asynccontextmanager
async def client_for(app):
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client,
    ):
        yield client


async def configure(db, path, vault_id):
    async with db.write_transaction() as session:
        await session.merge(AppSetting(key=STORAGE_CONFIG_KEY, value_json=json.dumps({
            "schema_version": 1, "library_dir": str(path), "vault_id": vault_id,
            "configured_at": utc_now(),
        })))


async def seed_media(db, data):
    async with db.write_transaction() as session:
        work = Work(
            aweme_id="100", storage_rel_dir="works/unknown/100", work_type="video",
            has_raw_latest=1, archive_status="archived",
        )
        session.add(work)
        await session.flush()
        asset = MediaAsset(
            work_id=work.id, role="video_primary", status="ready", mime_type="video/mp4",
            rel_path=f"{work.storage_rel_dir}/video.mp4", file_size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        session.add(asset)
        await session.flush()
    return work, asset


@pytest.fixture
async def storage_db(tmp_path):
    db = DatabaseManager(tmp_path / "data" / "dy_vault.db")
    upgrade_database(db.db_path)
    await db.initialize()
    try:
        yield db
    finally:
        await db.close()


async def test_db_storage_fails_closed_and_recovers_by_vault_identity(storage_db, tmp_path):
    root = tmp_path / "mounted"
    root.mkdir()
    config = Settings(
        data_dir=storage_db.db_path.parent, library_dir=tmp_path / "default",
        storage_allowed_roots=[tmp_path],
    )
    manager = StorageManager(config)
    vault_id = str(uuid4())
    try:
        await configure(storage_db, root, vault_id)
        await manager.initialize_from_db(storage_db)
        assert manager.source == "database"
        assert manager.configured_dir == root and manager.health_status == "offline"
        assert manager.health_code == "STORAGE_VOLUME_DETACHED"
        assert not list(root.iterdir())
        with pytest.raises(StorageUnavailableError) as error:
            manager.require_readable_layout()
        assert error.value.code == "STORAGE_OFFLINE"

        wrong_marker = paths.write_vault_marker_once(root)
        assert await manager.recheck_health() == "offline"
        assert manager.health_code == "STORAGE_IDENTITY_MISMATCH"
        assert paths.read_vault_marker(root) == wrong_marker
        assert not (root / ".tmp").exists()

        (root / paths.VAULT_MARKER_NAME).unlink()
        paths.write_vault_marker_once(root, vault_id)
        assert await manager.recheck_health() == "online"
        assert manager.vault_id == vault_id and manager.layout.root == root

        root.rename(tmp_path / "unmounted")
        assert await manager.recheck_health() == "offline"
        assert manager.health_code == "STORAGE_OFFLINE" and not root.exists()
    finally:
        manager.close()


async def test_database_path_constraints_are_enforced_on_reload(storage_db, tmp_path):
    root = tmp_path / "mounted"
    root.mkdir()
    marker = paths.write_vault_marker_once(root)
    manager = StorageManager(Settings(
        data_dir=storage_db.db_path.parent, library_dir=tmp_path / "default",
        storage_allowed_roots=[tmp_path],
    ))
    try:
        await configure(storage_db, f"{root}/.", marker.vault_id)
        await manager.initialize_from_db(storage_db)
        assert manager.health_status == "offline"
        assert await manager.recheck_health() == "offline"
        assert not (root / ".tmp").exists()

        await configure(storage_db, storage_db.db_path.parent, marker.vault_id)
        await manager.initialize_from_db(storage_db)
        assert manager.health_code == "STORAGE_PATH_CONFLICT"
    finally:
        manager.close()


async def test_read_only_database_library_still_serves_raw_and_media(storage_db, tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir()
    marker = paths.write_vault_marker_once(root)
    await configure(storage_db, root, marker.vault_id)
    data = b"media bytes"
    work, asset = await seed_media(storage_db, data)
    destination = root / asset.rel_path
    destination.parent.mkdir(parents=True)
    destination.write_bytes(data)
    (destination.parent / "raw_latest.json").write_text('{"aweme_id":"100"}')
    await storage_db.close()

    original_open = paths.os.open

    def deny_probe(path, flags, *args, **kwargs):
        if isinstance(path, str) and path.startswith(".dy-vault-probe-") and flags & paths.os.O_CREAT:
            raise OSError(errno.EROFS, "Read-only filesystem")
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(paths.os, "open", deny_probe)
    app = create_app(Settings(data_dir=storage_db.db_path.parent, library_dir=tmp_path / "default"))
    async with client_for(app) as client:
        storage = app.state.storage_manager
        assert storage.is_readable and not storage.is_writable
        assert storage.health_status == "read_only" and not (root / ".tmp").exists()
        assert app.state.scheduler._task is not None
        assert (await client.get(f"{API}/system/health")).status_code == 200
        assert (await client.get(f"{API}/media/{asset.id}")).content == data
        assert (await client.get(f"{API}/works/{work.id}/raw", params={"variant": "latest"})).json() == {
            "aweme_id": "100",
        }
        denied = await client.post(f"{API}/imports/uploads", json={}, headers={"Origin": "http://localhost"})
        assert denied.status_code == 503 and denied.json()["error"]["code"] == "STORAGE_READ_ONLY"


async def test_web_and_metadata_remain_available_offline(storage_db, tmp_path, monkeypatch):
    work, asset = await seed_media(storage_db, b"media bytes")
    await storage_db.close()
    root = tmp_path / "absent"
    app = create_app(Settings(data_dir=storage_db.db_path.parent, library_dir=root))
    async with client_for(app) as client:
        manager = app.state.storage_manager
        assert manager.source == "env_default" and manager.health_status == "offline"
        assert app.state.library_layout is None and not root.exists()
        assert app.state.scheduler._task is not None
        assert (await client.get(f"{API}/system/health")).status_code == 200
        assert (await client.get(f"{API}/works")).json()["items"][0]["id"] == work.id
        for path in (f"/media/{asset.id}", f"/works/{work.id}/raw?variant=latest"):
            response = await client.get(f"{API}{path}")
            assert response.status_code == 503 and response.json()["error"]["code"] == "STORAGE_OFFLINE"
        probed = []

        def check_disk(path, label):
            probed.append((path, label))
            return 100, 50, 50, 1

        monkeypatch.setattr("app.repositories.system_stats._read_disk_usage", check_disk)
        dashboard = (await client.get(f"{API}/system/dashboard")).json()["storage"]
        assert dashboard["storage_status"] == "offline"
        assert all(dashboard[field] is None for field in (
            "library_total_bytes", "library_used_bytes", "library_free_bytes", "same_filesystem",
        ))
        stats = (await client.get(f"{API}/system/stats")).json()
        assert stats["storage_status"] == "offline" and stats["library_free_bytes"] == 0
        assert probed == [(storage_db.db_path.parent, "data")] * 2
        root.mkdir()
        await app.state.scheduler.tick()
        assert manager.is_writable
        assert manager.layout.import_tmp_dir.is_dir()


async def test_hot_switch_releases_head_and_304_and_keeps_inflight_get(storage_db, tmp_path):
    original, target = tmp_path / "original", tmp_path / "target"
    old_bytes, new_bytes = b"first volume", b"other volume"
    _, asset = await seed_media(storage_db, old_bytes)
    for root, data in ((original, old_bytes), (target, new_bytes)):
        file = root / asset.rel_path
        file.parent.mkdir(parents=True)
        file.write_bytes(data)
    target_marker = paths.write_vault_marker_once(target)
    await storage_db.close()
    settings = Settings(data_dir=storage_db.db_path.parent, library_dir=original, scheduler_enabled=False)
    app = create_app(settings)

    async with client_for(app) as client:
        manager = app.state.storage_manager
        assert paths.read_vault_marker(original).vault_id == manager.vault_id
        url = f"{API}/media/{asset.id}"
        head = await client.head(url)
        assert head.status_code == 200
        cached = await client.get(url, headers={"If-None-Match": head.headers["etag"]})
        assert cached.status_code == 304
        assert await manager.wait_reads_drained(original, timeout=0)

        response = await app.state.media.respond(
            asset.id, method="GET", range_header=None, if_none_match=None, if_range=None,
        )
        assert not await manager.wait_reads_drained(original, timeout=0)
        async with manager.state_lock:
            manager.write_frozen = True
            with pytest.raises(StorageWriteFrozenError):
                manager.require_writable_layout()
            await configure(app.state.db_manager, target, target_marker.vault_id)
            probe = await manager.run_probe(lambda: paths.probe_storage_path(target))
            manager.apply_switched_layout(LibraryLayout(target), target_marker.vault_id, probe=probe)
            manager.write_frozen = False
        assert manager.source == "database" and app.state.library_layout.root == target
        assert app.state.works.layout == app.state.downloader.layout == app.state.importer.layout
        assert (await client.get(url)).content == new_bytes
        assert b"".join([chunk async for chunk in response.body_iterator]) == old_bytes
        assert await manager.wait_reads_drained(original, timeout=0)


async def test_io_report_is_throttled_and_notifies_only_on_health_changes(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    manager = StorageManager.from_layout(LibraryLayout(root))
    seen = []
    manager.register_health_callback(lambda storage: seen.append(storage.health_status))
    try:
        assert await manager.recheck_health() == "online"
        (root / paths.VAULT_MARKER_NAME).unlink()
        reports = [manager.report_io_error(OSError(errno.ESTALE, "fixture"), root=root) for _ in range(5)]
        await asyncio.gather(*reports)
        assert seen == ["offline"]
        assert manager.health_code == "STORAGE_VOLUME_DETACHED"
        checked_at = manager.checked_at
        await manager.report_io_error(OSError(errno.EROFS, "fixture"), root=root)
        assert manager.checked_at == checked_at
    finally:
        manager.close()


async def test_concurrent_reads_share_one_identity_probe_when_first_reader_cancels(
    tmp_path, monkeypatch
):
    storage = StorageManager.from_layout(LibraryLayout(tmp_path))
    assert await storage.recheck_health() == "online"
    read_marker = manager_module.read_vault_marker
    started, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    calls = []

    def delayed_marker(root):
        calls.append(root)
        loop.call_soon_threadsafe(started.set)
        release.wait(3)
        return read_marker(root)

    async def read():
        async with storage.track_read() as layout:
            return layout.root

    monkeypatch.setattr(manager_module, "read_vault_marker", delayed_marker)
    first = asyncio.create_task(read())
    remaining = []
    try:
        await asyncio.wait_for(started.wait(), 1)
        remaining = [asyncio.create_task(read()) for _ in range(8)]
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert storage._reads[tmp_path][0] == len(remaining)
        release.set()
        assert await asyncio.gather(*remaining) == [tmp_path] * len(remaining)
        assert calls == [tmp_path]
        assert storage.is_online
    finally:
        release.set()
        await asyncio.gather(first, *remaining, return_exceptions=True)
        await storage.aclose()


async def test_meta_export_schedules_health_recheck_without_waiting_for_state_lock(
    storage_db, tmp_path, monkeypatch
):
    work, _ = await seed_media(storage_db, b"fixture")
    root = tmp_path / "library"
    root.mkdir()
    storage = StorageManager.from_layout(LibraryLayout(root))
    works = WorksRepository(storage_db, storage)
    assert await storage.recheck_health() == "online"

    async def fail_export(*_args):
        raise OSError(errno.ESTALE, "filesystem changed")

    monkeypatch.setattr(works_repo, "export_committed_work", fail_export)
    try:
        async with storage.state_lock, asyncio.timeout(1):
            async with works.archive_transaction() as (_session, affected):
                affected.add(work.id)
            assert storage._io_recheck is not None and not storage._io_recheck.done()
        await asyncio.wait_for(storage._io_recheck, 1)
        assert storage.is_online
    finally:
        await storage.aclose()


async def test_timed_out_probes_keep_slots_until_worker_returns(tmp_path):
    manager = StorageManager.from_layout(LibraryLayout(tmp_path))
    stop = threading.Event()
    started = []
    try:
        def blocked():
            started.append(threading.current_thread().name)
            stop.wait(2)

        results = await asyncio.gather(
            *(manager.run_probe(blocked, timeout=0.1) for _ in range(6)), return_exceptions=True,
        )
        assert all(isinstance(result, TimeoutError) for result in results)
        assert len(started) == 2 and all(name.startswith("storage-probe") for name in started)
    finally:
        stop.set()
        assert await manager.run_probe(lambda: "released") == "released"
        manager.close()

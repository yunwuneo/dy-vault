import asyncio
import errno
import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.engine import URL

from alembic import command
from app.config import Settings
from app.db.models import (
    AppSetting,
    ImportBatch,
    MediaAsset,
    StorageMigration,
    SystemEvent,
    Work,
    utc_now,
)
from app.main import create_app
from app.services import storage_service
from app.storage import migration as migration_fs
from app.storage import paths
from app.storage.manager import STORAGE_CONFIG_KEY

API = "/api/v1"
ORIGIN = {"Origin": "http://localhost"}


@pytest.fixture
async def storage_vault(tmp_path):
    source = tmp_path / "library"
    source.mkdir()
    settings = Settings(
        data_dir=tmp_path / "data",
        library_dir=source,
        storage_allowed_roots=[tmp_path],
        scheduler_enabled=False,
        import_dir=None,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            yield app, client, source


async def seed_complete_archive(app, source):
    directory = "works/unknown/123"
    payloads = {
        f"{directory}/video.mp4": b"fixture video",
        f"{directory}/thumb.webp": b"fixture thumbnail",
        f"{directory}/raw_initial.json": b'{"initial":true}',
        f"{directory}/raw_latest.json": b'{"latest":true}',
        f"{directory}/meta.json": b'{"schema_version":1}',
        f"{directory}/import_source.json": b'{"source":"fixture"}',
        f"{directory}/raw_tombstone.json": b'{"reason":"fixture"}',
        "works/unknown/local_abcdef0123456789/images/001.png": b"fixture album image",
        "works/unknown/local_abcdef0123456789/meta.json": b"{}",
    }
    payloads["works/2024-01/777/orphan.bin"] = b"orphan file"
    for relative, data in payloads.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async with app.state.db_manager.write_transaction() as session:
        work = Work(
            aweme_id="123",
            work_type="video",
            archive_status="archived",
            storage_rel_dir=directory,
            has_raw_initial=1,
            has_raw_latest=1,
            has_import_source=1,
            raw_latest_sha256=sha256(payloads[f"{directory}/raw_latest.json"]).hexdigest(),
        )
        session.add(work)
        await session.flush()
        for role, relative in (
            ("video_primary", f"{directory}/video.mp4"),
            ("cover_thumb", f"{directory}/thumb.webp"),
        ):
            data = payloads[relative]
            session.add(
                MediaAsset(
                    work_id=work.id,
                    role=role,
                    status="ready",
                    rel_path=relative,
                    mime_type="application/octet-stream",
                    file_size_bytes=len(data),
                    sha256=sha256(data).hexdigest(),
                )
            )
        album = Work(
            aweme_id="local_abcdef0123456789",
            work_type="image_album",
            archive_status="archived",
            storage_rel_dir="works/unknown/local_abcdef0123456789",
        )
        session.add(album)
        await session.flush()
        relative = f"{album.storage_rel_dir}/images/001.png"
        data = payloads[relative]
        session.add(
            MediaAsset(
                work_id=album.id,
                role="image_slide",
                sort_order=1,
                status="ready",
                rel_path=relative,
                mime_type="image/png",
                file_size_bytes=len(data),
                sha256=sha256(data).hexdigest(),
            )
        )
    return payloads


async def settle_storage(app):
    async with asyncio.timeout(5):
        while app.state.storage_service._operation_in_progress():
            await asyncio.sleep(0.01)


async def mutation(client, route, **data):
    return await client.post(f"{API}/storage{route}", headers=ORIGIN, json=data)


async def wait_migration(client, migration_id, field="status", expected="succeeded"):
    for _ in range(300):
        response = await client.get(f"{API}/storage/migrations/{migration_id}")
        assert response.status_code == 200, response.text
        migration = response.json()
        value = migration[field]
        if value in {expected, "failed", "interrupted", "canceled", "partial"}:
            return migration
        await asyncio.sleep(0.01)
    pytest.fail(f"Storage migration {migration_id} did not finish")


async def start_migration(client, target, **options):
    response = await client.post(
        f"{API}/storage/migrations",
        headers=ORIGIN,
        json={"target_path": str(target), **options},
    )
    assert response.status_code == 202, response.text
    return response.json()


@pytest.mark.parametrize("protected", ["data", "library"])
async def test_probe_and_migration_reject_bind_mount_alias(storage_vault, monkeypatch, protected):
    _, client, source = storage_vault
    target = source.parent / "bind-alias"
    target.mkdir()
    protected_root = source.parent / protected
    real_stat = Path.stat

    def bind_stat(path, *, follow_symlinks=True):
        actual = protected_root if path == target and follow_symlinks else path
        return real_stat(actual, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", bind_stat)
    probe = await mutation(client, "/probe", path=str(target))
    assert probe.status_code == 200
    assert probe.json()["valid"] is False
    assert probe.json()["error_code"] == "STORAGE_PATH_CONFLICT"
    migration = await mutation(client, "/migrations", target_path=str(target))
    assert migration.status_code == 409
    assert migration.json()["error"]["code"] == "STORAGE_PATH_CONFLICT"
    assert not list(target.iterdir())


async def test_migration_rechecks_bind_mount_alias_before_preparing(storage_vault, monkeypatch):
    app, client, source = storage_vault
    target = source.parent / "late-bind"
    target.mkdir()
    service = app.state.storage_service
    prepare_target = service._prepare_target
    real_stat = Path.stat

    def bind_stat(path, *, follow_symlinks=True):
        actual = app.state.settings.data_dir if path == target and follow_symlinks else path
        return real_stat(actual, follow_symlinks=follow_symlinks)

    async def prepare_after_mount(probe):
        monkeypatch.setattr(Path, "stat", bind_stat)
        return await prepare_target(probe)

    monkeypatch.setattr(service, "_prepare_target", prepare_after_mount)
    started = await start_migration(client, target)
    result = await wait_migration(client, started["id"], expected="failed")
    assert result["error_code"] == "STORAGE_PATH_CONFLICT"
    assert not list(target.iterdir())


async def test_migration_requires_free_space_for_remaining_files_and_reserve(
    storage_vault, monkeypatch
):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "space"
    reserve = app.state.runtime_settings.current.min_free_disk_mb * 1024 * 1024
    rel, data = next(iter(payloads.items()))
    required = sum(map(len, payloads.values()))
    available = reserve + required - len(data)
    real_fstatvfs = migration_fs.os.fstatvfs

    def target_fstatvfs(fd):
        if Path(f"/proc/self/fd/{fd}").readlink() == target:
            return SimpleNamespace(f_bavail=available, f_frsize=1)
        return real_fstatvfs(fd)

    monkeypatch.setattr(migration_fs.os, "fstatvfs", target_fstatvfs)
    started = await start_migration(client, target)
    failed = await wait_migration(client, started["id"], expected="failed")
    assert failed["error_code"] == "DISK_SPACE_LOW", failed
    assert failed["files_copied"] == 0
    assert app.state.storage_manager.configured_dir == source
    async with app.state.db_manager.read_session() as session:
        assert await session.get(AppSetting, STORAGE_CONFIG_KEY) is None
    await settle_storage(app)

    existing = target / rel
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(data)
    resumed = await start_migration(client, target)
    completed = await wait_migration(client, resumed["id"])
    assert completed["status"] == "succeeded", completed
    assert completed["files_skipped"] == 1


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
async def test_migration_maps_copy_space_errors(storage_vault, monkeypatch, code):
    app, client, source = storage_vault
    await seed_complete_archive(app, source)

    def copy_full(*args, **kwargs):
        raise OSError(code, "test capacity error")

    monkeypatch.setattr(storage_service, "copy_file", copy_full)
    target = source.parent / "copy-full"
    started = await start_migration(client, target)
    result = await wait_migration(client, started["id"], expected="failed")
    assert result["error_code"] == "DISK_SPACE_LOW"
    assert result["failures"][0]["code"] == "DISK_SPACE_LOW"
    assert app.state.storage_manager.configured_dir == source


async def test_switch_constructs_layout_before_commit_and_isolates_health_callbacks(
    storage_vault, monkeypatch
):
    app, client, source = storage_vault
    manager = app.state.storage_manager
    target = source.parent / "switch-errors"
    target.mkdir()

    def fail_layout(path):
        assert path == target and not app.state.db_manager._writer_lock.locked()
        raise OSError("layout unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(storage_service, "LibraryLayout", fail_layout)
        failed = await mutation(client, "/switch", target_path=str(target), confirm_mismatch=True)
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "STORAGE_SWITCH_FAILED"
    assert manager.configured_dir == app.state.library_layout.root == source
    assert manager.is_writable
    async with app.state.db_manager.read_session() as session:
        assert await session.get(AppSetting, STORAGE_CONFIG_KEY) is None
        row = await session.scalar(select(StorageMigration))
        assert row.status == "failed" and row.switched_at is None

    observed = []

    def fail_callback(store):
        observed.append(store.state_lock.locked())
        raise OSError("health subscriber unavailable")

    def fail_expiration_event(_expired):
        raise OSError("event subscriber unavailable")

    manager._health_callbacks.insert(0, fail_callback)
    monkeypatch.setattr(app.state.importer, "publish_storage_expirations", fail_expiration_event)
    switched = await mutation(client, "/switch", target_path=str(target), confirm_mismatch=True)
    assert switched.status_code == 200, switched.text
    assert switched.json()["migration"]["status"] == "succeeded"
    assert observed == [True]
    assert manager.configured_dir == app.state.library_layout.root == target
    assert manager.is_writable
    async with app.state.db_manager.read_session() as session:
        setting = await session.get(AppSetting, STORAGE_CONFIG_KEY)
        assert json.loads(setting.value_json)["library_dir"] == str(target)
        row = await session.get(StorageMigration, switched.json()["migration"]["id"])
        assert row.status == "succeeded" and row.switched_at is not None


async def test_clean_unmount_writes_system_health_event(storage_vault):
    app, client, source = storage_vault
    target = source.parent / "mounted"
    target.mkdir()
    switched = await mutation(client, "/switch", target_path=str(target), confirm_mismatch=True)
    assert switched.status_code == 200, switched.text
    target.rename(source.parent / "detached")
    target.mkdir()

    subscriber = app.state.event_bus.subscribe()
    try:
        reloaded = await mutation(client, "/reload")
        assert reloaded.json()["health_code"] == "STORAGE_VOLUME_DETACHED"
        assert not list(target.iterdir())
        async with asyncio.timeout(3):
            while (event := await subscriber.queue.get()).name != "event.created":
                pass
        assert event.data["code"] == "STORAGE_VOLUME_DETACHED"
        assert event.data["category"] == "system"
        async with app.state.db_manager.read_session() as session:
            saved = await session.get(SystemEvent, event.data["id"])
            assert saved.code == "STORAGE_VOLUME_DETACHED" and saved.category == "system"
    finally:
        app.state.event_bus.unsubscribe(subscriber)


async def test_automatic_cleanup_registers_cancel_before_publishing_running(
    storage_vault, monkeypatch
):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "automatic"
    service = app.state.storage_service
    original_update = service._update
    running = asyncio.Event()
    release = asyncio.Event()

    async def pause_cleanup_update(migration_id, **values):
        if values.get("cleanup_status") != "running":
            return await original_update(migration_id, **values)
        registered = service._operation_lock.locked() and migration_id in service._cleanup_cancel
        row = await original_update(migration_id, **values)
        running.set()
        await release.wait()
        assert registered
        return row

    monkeypatch.setattr(service, "_update", pause_cleanup_update)
    async with app.state.storage_manager.track_read():
        started = await start_migration(client, target, source_policy="delete_source")
        try:
            await asyncio.wait_for(running.wait(), 5)
            stop = asyncio.create_task(mutation(client, f"/migrations/{started['id']}/cancel"))
        finally:
            release.set()
        response = await asyncio.wait_for(stop, 3)
        assert response.status_code == 200 and response.json()["cancel_requested"] is True

    result = await wait_migration(client, started["id"], "cleanup_status", "interrupted")
    assert result["cleanup_status"] == "interrupted"
    assert result["cleanup_files_deleted"] == 0
    assert all((source / rel).is_file() for rel in payloads)


async def test_cleanup_preflight_failure_keeps_manifest_for_retry(storage_vault):
    app, client, source = storage_vault
    await seed_complete_archive(app, source)
    target = source.parent / "cleanup-preflight"
    started = await start_migration(client, target)
    switched = await wait_migration(client, started["id"])
    assert switched["status"] == "succeeded"
    await settle_storage(app)
    manifest = app.state.settings.data_dir / "storage_migrations" / switched["manifest_rel_name"]
    original = manifest.read_bytes()
    manifest.write_bytes(b"invalid manifest")
    operation = f"/migrations/{started['id']}/cleanup-source"
    response = await mutation(client, operation, confirm_source_path=str(source))
    assert response.status_code == 202, response.text
    failure = await wait_migration(client, started["id"], "cleanup_status", "failed")
    assert failure["cleanup_status"] == "failed"
    assert failure["cleanup_files_deleted"] == 0
    assert failure["can_cleanup_source"]
    await settle_storage(app)
    manifest.write_bytes(original)
    response = await mutation(client, operation, confirm_source_path=str(source))
    assert response.status_code == 202, response.text
    completed = await wait_migration(client, started["id"], "cleanup_status")
    assert completed["cleanup_status"] == "succeeded"


async def test_migration_copies_complete_archive_hot_switches_and_cleans_safely(storage_vault):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "external"

    status = await client.get(f"{API}/storage")
    assert status.status_code == 200
    assert status.headers["cache-control"] == "no-store"
    assert status.json()["works_count"] == 2
    assert status.json()["media_files_count"] == 3
    assert {
        "works_count",
        "media_files_count",
        "media_total_bytes",
        "data_fs_type",
        "mount_point",
        "is_network_fs",
        "checked_at",
    } <= status.json().keys()

    probe = await mutation(client, "/probe", path=str(target))
    assert probe.status_code == 200, probe.text
    assert probe.json()["creatable"] and probe.json()["sample_checked_works"] == 2
    assert probe.json()["sample_matched_works"] == 0
    subscriber = app.state.event_bus.subscribe()
    started = await start_migration(client, target)
    migration = await wait_migration(client, started["id"])
    assert migration["status"] == "succeeded", migration
    assert migration["files_copied"] == len(payloads)
    assert migration["bytes_verified"] == sum(map(len, payloads.values()))
    assert migration["works_processed"] == 3
    assert migration["orphan_works_count"] == 1
    assert migration["can_cleanup_source"] is True
    assert all((target / relative).read_bytes() == data for relative, data in payloads.items())

    work = await app.state.works.get_work(1)
    async with app.state.db_manager.read_session() as session:
        asset = await session.scalar(select(MediaAsset).where(MediaAsset.role == "video_primary"))
    assert (await client.get(f"{API}/media/{asset.id}")).content == payloads[asset.rel_path]
    assert work.storage_rel_dir == "works/unknown/123"

    await settle_storage(app)
    events = []
    while not subscriber.queue.empty():
        event = subscriber.queue.get_nowait()
        if event.name.startswith("storage."):
            events.append(event)
    app.state.event_bus.unsubscribe(subscriber)
    assert {event.name for event in events} == {
        "storage.location.updated",
        "storage.migration.updated",
        "storage.migration.progress",
    }
    progress = [event.data for event in events if event.name == "storage.migration.progress"]
    assert all(item["cancel_requested"] is False for item in progress)
    assert progress[0]["works_processed"] == 1
    assert all(
        str(source) not in event.encode() and str(target) not in event.encode() for event in events
    )
    system_events = await client.get(f"{API}/events", params={"category": "system"})
    assert system_events.status_code == 200
    migration_events = [
        event
        for event in system_events.json()["items"]
        if event["code"].startswith("STORAGE_MIGRATION_")
    ]
    assert migration_events and all(event["category"] == "system" for event in migration_events)
    assert all(str(source) not in str(event["detail"]) for event in migration_events)

    rejected = await client.post(
        f"{API}/storage/migrations/{started['id']}/cleanup-source",
        headers=ORIGIN,
        json={"confirm_source_path": str(source.parent / "wrong")},
    )
    assert rejected.status_code == 409
    accepted = await client.post(
        f"{API}/storage/migrations/{started['id']}/cleanup-source",
        headers=ORIGIN,
        json={"confirm_source_path": str(source)},
    )
    assert accepted.status_code == 202, accepted.text
    cleaned = await wait_migration(client, started["id"], "cleanup_status", "succeeded")
    assert cleaned["cleanup_status"] == "succeeded"
    await settle_storage(app)
    assert not any((source / relative).exists() for relative in payloads)
    retried = await client.post(
        f"{API}/storage/migrations/{started['id']}/cleanup-source",
        headers=ORIGIN,
        json={"confirm_source_path": str(source)},
    )
    assert retried.status_code == 202 and retried.json()["cleanup_status"] == "succeeded"


async def test_mounts_serializes_candidate_and_allowed_paths(storage_vault, monkeypatch):
    _, client, source = storage_vault
    candidate = paths.MountCandidate(
        path=source,
        fs_type="exfat",
        is_network_fs=False,
        read_only=False,
        total_bytes=1000,
        used_bytes=500,
        free_bytes=500,
        is_current=True,
        is_same_fs_as_current=True,
        has_existing_library=True,
        writable_hint=True,
        warnings=(),
    )
    monkeypatch.setattr(storage_service, "list_mount_candidates", lambda **_: [candidate])
    response = await client.get(f"{API}/storage/mounts")
    assert response.status_code == 200, response.text
    assert response.json()["mounts"][0]["path"] == str(source)
    assert response.json()["allowed_roots"] == [str(source.parent)]


async def test_storage_endpoints_are_session_only_and_errors_are_no_store(tmp_path):
    from app.security.auth import generate_api_key, hash_token_sha256

    source = tmp_path / "library"
    source.mkdir()
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            library_dir=source,
            storage_allowed_roots=[tmp_path],
            scheduler_enabled=False,
            auth_mode="password",
            admin_password="fixture password",
            import_dir=None,
        )
    )
    async with app.router.lifespan_context(app):
        key, prefix = generate_api_key()
        await app.state.api_key_store.create("fixture", prefix, hash_token_sha256(key))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            for path, operations in app.openapi()["paths"].items():
                if not path.startswith(f"{API}/storage"):
                    continue
                for method in operations:
                    response = await client.request(
                        method,
                        path.replace("{migration_id}", "1"),
                        headers={"Authorization": f"Bearer {key}", **ORIGIN},
                        json={} if method == "post" else None,
                    )
                    assert response.status_code == 403, (path, response.text)
                    assert response.headers["cache-control"] == "no-store"
            login = await client.post(
                f"{API}/auth/login", headers=ORIGIN, json={"password": "fixture password"}
            )
            assert login.status_code == 200
            forbidden = await client.post(
                f"{API}/storage/reload", headers={"Origin": "https://other.invalid"}
            )
            assert forbidden.status_code == 403 and forbidden.headers["cache-control"] == "no-store"


def test_0005_storage_migration_schema(tmp_path):
    db_path = tmp_path / "storage.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))
    command.upgrade(config, "0004")
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES ('existing', '1', 't')"
        )
    command.upgrade(config, "0005")
    with closing(sqlite3.connect(db_path)) as db, db:
        assert db.execute(
            "SELECT value_json FROM app_settings WHERE key = 'existing'"
        ).fetchone() == ("1",)
        assert {row[1] for row in db.execute("PRAGMA index_list(storage_migrations)")} == {
            "uq_storage_migrations_active",
            "uq_storage_migrations_active_cleanup",
            "idx_storage_migrations_created",
            "idx_storage_migrations_status",
        }

        def insert(**overrides):
            values = {
                "mode": "migrate",
                "status": "running",
                "source_path": "/mnt/a",
                "target_path": "/mnt/b",
                "started_at": "t",
                "created_at": "t",
                "updated_at": "t",
                **overrides,
            }
            columns, parameters = ", ".join(values), ", ".join("?" for _ in values)
            return db.execute(
                f"INSERT INTO storage_migrations ({columns}) VALUES ({parameters})",
                tuple(values.values()),
            ).lastrowid

        first = insert()
        with pytest.raises(sqlite3.IntegrityError, match="uq_storage_migrations_active"):
            insert(status="switching")
        db.execute("UPDATE storage_migrations SET status = 'interrupted' WHERE id = ?", (first,))
        for invalid in (
            {"mode": "invalid"},
            {"status": "invalid"},
            {"source_path": ""},
            {"target_path": "/mnt/a"},
            {"source_policy": "invalid"},
            {"conflict_policy": "invalid"},
            {"verify_readback": -1},
            {"allow_missing_source_files": 2},
            {"same_filesystem": 3},
            {"failures_truncated": 2},
            {"works_processed": -1},
            {"cleanup_bytes_freed": -1},
            {"manifest_rel_name": "other"},
            {"cleanup_status": "invalid"},
            {"cleanup_status": "pending"},
            {"switched_at": "t"},
            {"status": "succeeded"},
            {"mode": "switch_only", "source_policy": "delete_source"},
            {
                "mode": "switch_only",
                "status": "succeeded",
                "switched_at": "t",
                "cleanup_status": "pending",
            },
        ):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
                insert(**invalid)
        cleaning = insert(status="succeeded", switched_at="t", cleanup_status="running")
        with pytest.raises(sqlite3.IntegrityError, match="uq_storage_migrations_active_cleanup"):
            insert(status="succeeded", switched_at="t", cleanup_status="running")
        assert insert(status="switching") > cleaning
        assert db.execute(
            """
            SELECT source_policy, conflict_policy, verify_readback, allow_missing_source_files,
                   same_filesystem, failures_json, cleanup_failures_json, bytes_verified
            FROM storage_migrations WHERE id = ?
        """,
            (first,),
        ).fetchone() == ("keep_source", "abort", 1, 0, None, "[]", "[]", 0)
    command.downgrade(config, "0004")
    with closing(sqlite3.connect(db_path)) as db:
        assert (
            db.execute(
                "SELECT name FROM sqlite_master WHERE name = 'storage_migrations'"
            ).fetchone()
            is None
        )
        assert db.execute(
            "SELECT value_json FROM app_settings WHERE key = 'existing'"
        ).fetchone() == ("1",)


async def test_cancel_then_resume_verified_files_and_reject_conflict(storage_vault, monkeypatch):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "resume"
    service = app.state.storage_service
    first_copy = asyncio.Event()
    proceed = asyncio.Event()
    original_io = storage_service.run_file_io

    async def pause_after_copy(action, *args, **kwargs):
        result = await original_io(action, *args, **kwargs)
        if action is storage_service.copy_file and not first_copy.is_set():
            first_copy.set()
            await proceed.wait()
        return result

    monkeypatch.setattr(storage_service, "run_file_io", pause_after_copy)
    first = await start_migration(client, target)
    try:
        await asyncio.wait_for(first_copy.wait(), 3)
        assert app.state.creators._meta_paused
        assert app.state.storage_manager.write_frozen
        assert (await client.get(f"{API}/system/stats")).json()["storage_migration_active"]
        competing = await mutation(client, "/migrations", target_path=str(source.parent / "other"))
        assert (competing.status_code, competing.json()["error"]["code"]) == (
            409,
            "STORAGE_MIGRATION_ACTIVE",
        )
        subscriber = app.state.event_bus.subscribe()
        try:
            canceled = await mutation(client, f"/migrations/{first['id']}/cancel")
            assert canceled.status_code == 200 and canceled.json()["cancel_requested"] is True
            event = subscriber.queue.get_nowait()
            assert event.name == "storage.migration.updated"
            assert event.data["id"] == first["id"] and event.data["cancel_requested"] is True
            refreshed = await client.get(f"{API}/storage/migrations/{first['id']}")
            assert refreshed.json()["cancel_requested"] is True
        finally:
            app.state.event_bus.unsubscribe(subscriber)
    finally:
        proceed.set()
    result = await wait_migration(client, first["id"], expected="canceled")
    assert result["status"] == "canceled" and result["error_code"] == "USER_CANCELED"
    assert result["cancel_requested"] is False
    await settle_storage(app)
    assert not app.state.creators._meta_paused
    assert app.state.storage_manager.is_writable
    assert all((source / rel).read_bytes() == data for rel, data in payloads.items())
    assert not list((target / ".tmp").glob("*.part"))

    bad_rel = "works/unknown/123/video.mp4"
    (target / bad_rel).parent.mkdir(parents=True, exist_ok=True)
    (target / bad_rel).write_bytes(b"conflict")
    second = await start_migration(client, target)
    conflict = await wait_migration(client, second["id"], expected="failed")
    assert conflict["error_code"] == "TARGET_FILE_CONFLICT"
    assert (target / bad_rel).read_bytes() == b"conflict"
    await settle_storage(app)
    assert service.storage.configured_dir == source

    (target / bad_rel).unlink()
    switching = asyncio.Event()
    release_switch = asyncio.Event()
    finalize = service._finalize_target

    async def pause_switch(*args, **kwargs):
        switching.set()
        await release_switch.wait()
        return await finalize(*args, **kwargs)

    monkeypatch.setattr(service, "_finalize_target", pause_switch)
    third = await start_migration(client, target)
    try:
        await asyncio.wait_for(switching.wait(), 3)
        refused = await mutation(client, f"/migrations/{third['id']}/cancel")
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "STORAGE_MIGRATION_SWITCHING"
    finally:
        release_switch.set()
    completed = await wait_migration(client, third["id"])
    assert completed["status"] == "succeeded"
    assert completed["files_skipped"] >= 1
    assert completed["files_copied"] + completed["files_skipped"] == len(payloads)


@pytest.mark.parametrize("policy", ["keep_source", "delete_source"])
async def test_cleanup_verifies_both_copies_and_can_retry(storage_vault, policy):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "cleanup"
    async with app.state.storage_manager.track_read():
        started = await start_migration(client, target, source_policy=policy)
        migration = await wait_migration(client, started["id"])
        assert migration["status"] == "succeeded", migration
        assert all((source / relative).exists() for relative in payloads)
        source_change, target_change = list(payloads)[:2]
        (source / source_change).write_bytes(b"s" * len(payloads[source_change]))
        (target / target_change).write_bytes(b"t" * len(payloads[target_change]))
    if policy == "keep_source":
        await settle_storage(app)
        response = await mutation(
            client, f"/migrations/{started['id']}/cleanup-source", confirm_source_path=str(source)
        )
        assert response.status_code == 202, response.text
    partial = await wait_migration(client, started["id"], "cleanup_status", "partial")
    assert partial["cleanup_files_skipped"] == 2
    assert partial["cleanup_files_deleted"] == len(payloads) - 2
    assert (source / source_change).exists()
    assert (source / target_change).exists()
    await settle_storage(app)
    (source / source_change).write_bytes(payloads[source_change])
    (target / target_change).write_bytes(payloads[target_change])
    response = await mutation(
        client, f"/migrations/{started['id']}/cleanup-source", confirm_source_path=str(source)
    )
    assert response.status_code == 202, response.text
    finished = await wait_migration(client, started["id"], "cleanup_status")
    assert finished["cleanup_status"] == "succeeded"
    assert finished["cleanup_files_deleted"] == len(payloads)


async def test_can_stop_cleanup_and_retry_without_touching_active_archive(storage_vault, monkeypatch):
    app, client, source = storage_vault
    payloads = await seed_complete_archive(app, source)
    target = source.parent / "cleanup-cancel"
    migration = await start_migration(client, target)
    migration_id = migration["id"]
    await wait_migration(client, migration_id)
    await settle_storage(app)

    original_io = storage_service.run_file_io
    paused = asyncio.Event()
    release = asyncio.Event()
    processed = 0

    async def pause_before_second_cleanup(fn, *args, **kwargs):
        nonlocal processed
        if fn is storage_service.cleanup_file:
            processed += 1
            if processed == 2:
                paused.set()
                await release.wait()
        return await original_io(fn, *args, **kwargs)

    monkeypatch.setattr(storage_service, "run_file_io", pause_before_second_cleanup)
    cleanup_url = f"/migrations/{migration_id}/cleanup-source"
    response = await mutation(client, cleanup_url, confirm_source_path=str(source))
    assert response.status_code == 202, response.text
    try:
        await asyncio.wait_for(paused.wait(), 3)
        response = await client.get(f"{API}/storage/migrations/{migration_id}")
        assert response.json()["cleanup_files_deleted"] == 1
        assert response.json()["cleanup_status"] == "running"
        assert not (await client.get(f"{API}/system/stats")).json()["storage_migration_active"]
        dashboard = (await client.get(f"{API}/system/dashboard")).json()
        assert dashboard["storage"]["storage_migration_active"] is False
        assert app.state.storage_manager.is_writable
        response = await mutation(client, f"/migrations/{migration_id}/cancel")
        assert response.status_code == 200 and response.json()["cancel_requested"] is True
        status = (await client.get(f"{API}/storage")).json()
        assert status["active_migration"]["cancel_requested"] is True
    finally:
        release.set()
    stopped = await wait_migration(client, migration_id, "cleanup_status", "interrupted")
    assert stopped["status"] == "succeeded"
    assert stopped["cancel_requested"] is False
    assert stopped["cleanup_files_deleted"] == 1
    assert sum((source / relative).exists() for relative in payloads) == len(payloads) - 1
    assert all((target / relative).read_bytes() == content for relative, content in payloads.items())

    await settle_storage(app)
    response = await mutation(client, cleanup_url, confirm_source_path=str(source))
    assert response.status_code == 202, response.text
    finished = await wait_migration(client, migration_id, "cleanup_status")
    assert finished["cleanup_files_deleted"] == len(payloads)
    assert finished["cleanup_bytes_freed"] == sum(map(len, payloads.values()))
    assert all((target / relative).read_bytes() == content for relative, content in payloads.items())


async def test_switch_and_reset_with_confirmation_staging_and_offline_rescue(storage_vault):
    app, client, source = storage_vault
    target = source.parent / "switch"
    target.mkdir()
    (target / "unrelated.txt").write_text("keep this")
    paths.write_vault_marker_once(target)
    denied = await mutation(client, "/switch", target_path=str(target))
    assert denied.status_code == 409
    assert denied.json()["error"]["details"] == {
        "requires_non_empty_confirmation": True,
        "requires_mismatch_confirmation": True,
    }
    async with app.state.db_manager.write_transaction() as session:
        preview = ImportBatch(mode="upload", status="preview_ready")
        session.add(preview)
        await session.flush()
    stage = source / ".tmp" / "imports" / str(preview.id)
    stage.mkdir(parents=True, exist_ok=True)

    options = {"target_path": str(target), "confirm_non_empty": True, "confirm_mismatch": True}
    blocked = await mutation(client, "/switch", **options)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "STORAGE_IMPORT_STAGING_ACTIVE"
    moved = await mutation(client, "/switch", **options, discard_staged_uploads=True)
    assert moved.status_code == 200, moved.text
    assert moved.json()["migration"]["mode"] == "switch_only"
    assert moved.json()["storage"]["configured_path"] == str(target)
    async with app.state.db_manager.read_session() as session:
        assert (await session.get(ImportBatch, preview.id)).status == "canceled"
    assert (target / "unrelated.txt").read_text() == "keep this"

    target.rename(source.parent / "unplugged")
    reload = await mutation(client, "/reload")
    assert reload.status_code == 200 and reload.json()["health"] == "offline"
    unconfirmed = await mutation(client, "/reset-to-default")
    assert unconfirmed.status_code == 409
    reset = await mutation(client, "/reset-to-default", confirm_mismatch=True)
    assert reset.status_code == 200, reset.text
    assert reset.json()["storage"]["source"] == "env_default"
    assert reset.json()["storage"]["library"]["root"] == str(source)
    async with app.state.db_manager.read_session() as session:
        assert await session.get(AppSetting, STORAGE_CONFIG_KEY) is None


async def test_same_path_reset_expires_directory_previews(storage_vault):
    app, client, source = storage_vault
    database = app.state.db_manager
    manager = app.state.storage_manager
    async with database.write_transaction() as session:
        session.add(
            AppSetting(
                key=STORAGE_CONFIG_KEY,
                value_json=json.dumps(
                    {"schema_version": 1, "library_dir": str(source), "vault_id": manager.vault_id}
                ),
            )
        )
        preview = ImportBatch(mode="directory", status="preview_ready", source_subpath="fixture")
        session.add(preview)
        await session.flush()
    await manager.initialize_from_db(database)
    assert manager.source == "database"

    response = await mutation(client, "/reset-to-default")
    assert response.status_code == 200, response.text
    assert response.json()["storage"]["source"] == "env_default"
    assert response.json()["migration"] is None
    async with database.read_session() as session:
        assert (await session.get(ImportBatch, preview.id)).status == "expired"


@pytest.mark.parametrize(
    "blocker", ["active_sync_jobs", "active_download_tasks", "active_import_batches"]
)
async def test_busy_archives_reject_migration(storage_vault, monkeypatch, blocker):
    app, client, source = storage_vault
    if blocker == "active_sync_jobs":
        monkeypatch.setattr(app.state.coordinator, "has_active_workers", lambda: True)
    elif blocker == "active_download_tasks":
        monkeypatch.setattr(app.state.downloader, "has_running", lambda: True)
    else:
        async with app.state.db_manager.write_transaction() as session:
            session.add(ImportBatch(mode="upload", status="uploading"))
    response = await mutation(client, "/migrations", target_path=str(source.parent / "target"))
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "STORAGE_BUSY"
    assert response.json()["error"]["details"][blocker] == 1
    assert app.state.storage_manager.is_writable


@pytest.mark.parametrize("state", ["running", "switching", "cleanup"])
async def test_startup_recovers_interrupted_storage_operations(tmp_path, state):
    source, target = tmp_path / "library", tmp_path / "external"
    source.mkdir()
    (target / ".tmp").mkdir(parents=True)
    settings = Settings(data_dir=tmp_path / "data", library_dir=source, scheduler_enabled=False)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        now = utc_now()
        row = StorageMigration(
            mode="migrate",
            source_path=str(source),
            target_path=str(target),
            status="succeeded" if state == "cleanup" else state,
            cleanup_status="running" if state == "cleanup" else "not_requested",
            switched_at=now if state == "cleanup" else None,
            started_at=now,
            created_at=now,
            updated_at=now,
        )
        async with app.state.db_manager.write_transaction() as session:
            session.add(row)
            await session.flush()
        part = target / ".tmp" / f"mig_{row.id}_deadbeef.part"
        part.write_bytes(b"incomplete")

    restarted = create_app(settings)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted), base_url="http://localhost"
        ) as client:
            response = await client.get(f"{API}/storage/migrations/{row.id}")
            assert response.status_code == 200
            field = "cleanup_status" if state == "cleanup" else "status"
            assert response.json()[field] == "interrupted"
            assert not (await client.get(f"{API}/system/stats")).json()["storage_migration_active"]
            events = (await client.get(f"{API}/events")).json()["items"]
            assert events[0]["code"] == "STORAGE_MIGRATION_INTERRUPTED"
            assert events[0]["category"] == "system"
            assert str(source) not in str(events) and str(target) not in str(events)
    if state != "cleanup":
        assert not part.exists()


async def test_startup_recovery_commits_before_probing_unresponsive_target(
    storage_vault, monkeypatch
):
    app, _, source = storage_vault
    database = app.state.db_manager
    service = app.state.storage_service
    async with database.write_transaction() as session:
        now = utc_now()
        row = StorageMigration(
            mode="migrate",
            source_path=str(source),
            target_path=str(source.parent / "unresponsive"),
            status="running",
            started_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.flush()

    original_probe = service.storage.run_probe
    release = Event()
    started = Event()

    def wait_for_target(*_args):
        started.set()
        release.wait(3)

    async def short_probe(fn):
        assert not database._writer_lock.locked()
        assert (await service.get_migration(row.id))["status"] == "interrupted"
        return await original_probe(fn, timeout=0.1)

    monkeypatch.setattr(storage_service, "remove_migration_parts", wait_for_target)
    monkeypatch.setattr(service.storage, "run_probe", short_probe)
    try:
        await asyncio.wait_for(service.recover_on_startup(), 1)
        assert started.is_set()
    finally:
        release.set()

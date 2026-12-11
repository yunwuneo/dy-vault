import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import delete, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError, OperationalError

from alembic import command
from app.db.migrations import upgrade_database
from app.db.models import (
    Account,
    AppSetting,
    Collection,
    CollectionItem,
    DownloadTask,
    MediaAsset,
    SyncJob,
    SystemEvent,
    Work,
    WorkRelation,
)
from app.repositories.works_repo import AssetCandidate
from app.security.crypto import CredentialCipher


def test_migration_handles_url_delimiters_and_ignores_fts_shadow_tables(tmp_path):
    db_path = tmp_path / "archive?tag#1%.db"
    upgrade_database(db_path)
    assert db_path.is_file()
    with closing(sqlite3.connect(db_path)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0004",)

    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))
    command.check(config)


@pytest.mark.parametrize("remainder", [0, 1, 2])
async def test_persists_encrypted_credentials_with_canonical_padding(archive, remainder):
    _, _, jobs = archive
    account = await jobs.create_account("Demo")
    cipher = CredentialCipher(b"\x01" * 32)
    payload = {"cookie": "x" * (remainder + 1)}
    assert len(json.dumps(payload).encode()) % 3 == remainder
    encrypted = cipher.encrypt_json(account.id, payload)
    assert len(encrypted) - len(encrypted.rstrip("=")) == (2, 1, 0)[remainder]
    await jobs.update(Account, account.id, credentials_enc=encrypted)
    persisted = await jobs.get(Account, account.id)
    assert persisted.credentials_enc == encrypted
    assert cipher.decrypt_json(account.id, persisted.credentials_enc) == payload


async def test_settings_reads_filter_reserved_keys_before_pagination(archive):
    db, _, jobs = archive
    await jobs.set_setting("A", 1)
    async with db.write_transaction() as session:
        session.add(AppSetting(key="_auth_password_salt", value_json='"example"'))
    assert await jobs.get(AppSetting, "_auth_password_salt") is None
    assert await jobs.list(AppSetting, key="_auth_password_salt") == []
    assert [setting.key for setting in await jobs.list(AppSetting, limit=1)] == ["A"]


async def test_migration_version_pragmas_and_schema(archive):
    db, _, _ = archive
    upgrade_database(db.db_path)
    async with db.read_session() as session:
        assert await session.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
        assert (await session.execute(text("PRAGMA foreign_key_check"))).all() == []
        for pragma, expected in (
            ("journal_mode", "wal"),
            ("foreign_keys", 1),
            ("busy_timeout", 5000),
            ("synchronous", 1),
            ("temp_store", 2),
            ("query_only", 1),
        ):
            assert await session.scalar(text(f"PRAGMA {pragma}")) == expected
        tables = set(
            await session.scalars(text("SELECT name FROM sqlite_master WHERE type='table'"))
        )
        assert tables >= {
            "accounts",
            "works",
            "works_fts",
            "work_relations",
            "import_batches",
            "import_items",
            "import_staging_files",
            "collections",
            "collection_items",
            "creators",
            "creator_works",
            "media_assets",
            "work_snapshots",
            "sync_cursors",
            "sync_jobs",
            "download_tasks",
            "system_events",
            "notification_channels",
            "app_settings",
            "auth_sessions",
            "api_keys",
            "change_log",
        }
        indexes = await session.execute(text("PRAGMA index_list('works')"))
        assert {index[1] for index in indexes if index[1].startswith("idx_works_")} == {
            "idx_works_published_at",
            "idx_works_first_seen_at",
            "idx_works_availability",
            "idx_works_archive_status",
            "idx_works_work_type",
            "idx_works_author_sec_uid",
            "idx_works_disappeared_at",
            "idx_works_total_size_bytes",
        }
        with pytest.raises(OperationalError, match="readonly"):
            await session.execute(text("DELETE FROM accounts"))


async def test_foreign_keys_and_active_unique_indexes(archive):
    db, works, jobs = archive
    account = await jobs.create_account("Demo", sec_uid="example")
    await jobs.create_account("Pending")
    await jobs.create_account("Unconfigured")
    with pytest.raises(IntegrityError):
        await jobs.create_account("Duplicate", sec_uid="example")

    work = await works.upsert_work("123456", {"availability": "private_upstream"})
    collection = await works.upsert_collection(account.id, "demo", "Demo")
    current = await jobs.create_sync_job(account.id, "all", "deep", "manual", status="running")
    await jobs.create_sync_job(account.id, "manual_url", "single", "manual", target_ref="123456")
    with pytest.raises(IntegrityError):
        await jobs.create_sync_job(account.id, "like", "deep", "manual")
    await works.upsert_work_relation(account.id, work.id, "like", job_id=current.id)
    await works.upsert_collection_item(collection.id, work.id, job_id=current.id)
    await works.upsert_collection(account.id, "demo", "Demo", job_id=current.id)
    event = await jobs.create_system_event(
        "warning", "system", "TEST", "Interrupted", job_id=current.id
    )

    async with db.write_transaction() as session:
        asset = MediaAsset(work_id=work.id, role="video_primary")
        session.add(asset)
        await session.flush()
    download = await jobs.create_download_task(work.id, asset.id, job_id=current.id)
    with pytest.raises(IntegrityError):
        await jobs.create_download_task(work.id, asset.id, status="running")

    for model, key in ((Work, work.id), (Account, account.id), (Collection, collection.id)):
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            async with db.write_transaction() as session:
                await session.execute(delete(model).where(model.id == key))
    assert await jobs.delete(SyncJob, current.id)
    async with db.read_session() as session:
        for model in (WorkRelation, CollectionItem, Collection):
            record = await session.scalar(select(model))
            assert record.last_seen_job_id is None
        assert (await session.get(DownloadTask, download.id)).job_id is None
        assert (await session.get(SystemEvent, event.id)).job_id is None
    await jobs.create_sync_job(account.id, "like", "deep", "manual")
    await jobs.update(DownloadTask, download.id, status="failed")
    await jobs.create_download_task(work.id, asset.id)


async def test_concurrent_read_modify_write_and_rollback(archive):
    db, _, jobs = archive
    account = await jobs.create_account("Serial", poll_interval_minutes=0)

    async def increment():
        async with db.write_transaction() as session:
            record = await session.get(Account, account.id)
            await asyncio.sleep(0)
            record.poll_interval_minutes += 1

    await asyncio.gather(*(increment() for _ in range(30)))
    with pytest.raises(RuntimeError):
        async with db.write_transaction() as session:
            record = await session.get(Account, account.id)
            record.poll_interval_minutes = 999
            raise RuntimeError("rollback")
    assert (await jobs.get(Account, account.id)).poll_interval_minutes == 30


async def test_startup_recovery_via_lifespan(archive):
    from app.config import Settings
    from app.main import create_app

    db, works, jobs = archive
    account = await jobs.create_account("Demo")
    work = await works.upsert_work(
        "654321",
        {
            "work_type": "video",
            "video": {"play_addr": {"url_list": ["example"]}},
            "author": {"uid": 1},
        },
        assets=(AssetCandidate("video_primary"), AssetCandidate("cover_origin")),
    )
    async with db.read_session() as session:
        asset_id = await session.scalar(
            select(MediaAsset.id).where(MediaAsset.role == "video_primary")
        )
    job = await jobs.create_sync_job(account.id, "like", "deep", "manual", status="running")
    task = await jobs.create_download_task(
        work.id, asset_id, job_id=job.id, status="running", attempt_count=2
    )
    await works.set_asset_status(asset_id, "downloading")
    assert (await works.get_work(work.id)).archive_status == "downloading"
    orphan = works.layout.tmp_dir / "orphan.part"
    orphan.write_bytes(b"incomplete")
    # Start the real application against the same database after the old pool has closed.
    await db.close()
    app = create_app(Settings(data_dir=db.db_path.parent, library_dir=works.layout.root))
    async with app.router.lifespan_context(app):
        assert not orphan.exists()
        async with app.state.db_manager.read_session() as session:
            recovered_job = await session.get(SyncJob, job.id)
            assert (recovered_job.status, recovered_job.error_code) == (
                "failed",
                "STARTUP_RECOVERY",
            )
            recovered_task = await session.get(DownloadTask, task.id)
            assert (recovered_task.status, recovered_task.attempt_count) == ("queued", 2)
            assert (await session.get(MediaAsset, asset_id)).status == "pending"
            assert (await session.get(Work, work.id)).archive_status == "pending"


def test_revision_0004_preserves_children_and_autoincrement_on_round_trip(tmp_path):
    db_path = tmp_path / "creators.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))
    command.upgrade(config, "0003")
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            INSERT INTO accounts(id, label, created_at, updated_at) VALUES (1, 'Fixture', 't', 't');
            INSERT INTO works(
                id, aweme_id, storage_rel_dir, first_seen_at, last_seen_at, created_at, updated_at
            ) VALUES (1, '123', 'works/unknown/123', 't', 't', 't', 't');
            INSERT INTO sync_jobs(id, account_id, scope, mode, trigger, status, created_at)
            VALUES (1, 1, 'like', 'deep', 'manual', 'succeeded', 't'),
                   (100, 1, 'like', 'deep', 'manual', 'succeeded', 't');
            DELETE FROM sync_jobs WHERE id = 100;
            INSERT INTO work_relations(
                account_id, work_id, source_type, first_seen_at, last_seen_at, last_seen_job_id
            ) VALUES (1, 1, 'like', 't', 't', 1);
            INSERT INTO collections(
                id, account_id, remote_id, name, first_seen_at, last_seen_at, updated_at, last_seen_job_id
            ) VALUES (1, 1, '2', 'List', 't', 't', 't', 1);
            INSERT INTO collection_items(
                collection_id, work_id, first_seen_at, last_seen_at, last_seen_job_id
            ) VALUES (1, 1, 't', 't', 1);
            INSERT INTO media_assets(id, work_id, role, created_at, updated_at)
            VALUES (1, 1, 'video_primary', 't', 't');
            INSERT INTO download_tasks(work_id, asset_id, job_id, created_at, updated_at)
            VALUES (1, 1, 1, 't', 't');
            INSERT INTO system_events(job_id, level, category, code, message, created_at)
            VALUES (1, 'info', 'sync', 'FIXTURE', 'Fixture', 't');
            INSERT INTO import_batches(id, mode, created_at, updated_at)
            VALUES (1, 'upload', 't', 't'), (100, 'upload', 't', 't');
            DELETE FROM import_batches WHERE id = 100;
            INSERT INTO import_staging_files(batch_id, blob_name, rel_path, file_size_bytes, created_at)
            VALUES (1, 'file', 'file.mp4', 1024, 't');
            INSERT INTO import_items(id, batch_id, group_key, detected_format, match_status, created_at, updated_at)
            VALUES (1, 1, 'file', 'pure_media', 'new', 't', 't'),
                   (100, 1, 'other', 'pure_media', 'new', 't', 't');
            DELETE FROM import_items WHERE id = 100;
            INSERT INTO change_log(seq, entity_type, entity_id, op, changed_at)
            VALUES (1, 'work', 1, 'upsert', 't'), (100, 'work', 1, 'upsert', 't');
            DELETE FROM change_log WHERE seq = 100;
        """)

    for version in ("0004", "0003"):
        if version == "0004":
            command.upgrade(config, "head")
            command.check(config)
        else:
            command.downgrade(config, "-1")

        with closing(sqlite3.connect(db_path)) as db, db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (version,)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            for table, column in (
                ("work_relations", "last_seen_job_id"),
                ("collections", "last_seen_job_id"),
                ("collection_items", "last_seen_job_id"),
                ("download_tasks", "job_id"),
                ("system_events", "job_id"),
                ("import_staging_files", "batch_id"),
                ("import_items", "batch_id"),
            ):
                assert db.execute(f"SELECT {column} FROM {table}").fetchall() == [(1,)]
            sequences = dict(db.execute("SELECT name, seq FROM sqlite_sequence"))
            for table in ("change_log", "import_batches", "import_items", "sync_jobs"):
                assert sequences[table] == 100
            if version == "0004":
                assert db.execute("SELECT target_mode FROM import_batches").fetchall() == [("library",)]
                assert db.execute("SELECT creator_action FROM import_items").fetchall() == [(None,)]
                db.execute("UPDATE accounts SET sync_scopes_json = ?", ('["like","creators"]',))
        if version == "0004":
            with pytest.raises(RuntimeError, match="while creator data exists"):
                command.downgrade(config, "0003")
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("UPDATE accounts SET sync_scopes_json = ?", ('["like"]',))

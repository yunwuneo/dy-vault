import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.engine import URL

from alembic import command


def test_revision_0003_backfills_owner_and_downgrades_leaf_table(tmp_path):
    db_path = tmp_path / "schema.db"
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["sqlalchemy_url"] = URL.create("sqlite", database=str(db_path))
    command.upgrade(config, "0002")
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.executescript("""
            INSERT INTO accounts(id, label, created_at, updated_at) VALUES (1, 'Fixture', 't', 't');
            INSERT INTO works(
                id, aweme_id, storage_rel_dir, first_seen_at, last_seen_at, created_at, updated_at
            ) VALUES (1, '123', 'works/unknown/123', 't', 't', 't', 't');
            INSERT INTO media_assets(id, work_id, role, created_at, updated_at)
            VALUES (1, 1, 'video_primary', 't', 't');
            INSERT INTO sync_jobs(id, account_id, scope, mode, trigger, created_at)
            VALUES (1, 1, 'like', 'incremental', 'manual', 't');
            INSERT INTO work_relations(
                account_id, work_id, source_type, first_seen_at, last_seen_at, last_seen_job_id
            ) VALUES (1, 1, 'like', 't', 't', 1);
            INSERT INTO download_tasks(
                id, work_id, asset_id, job_id, status, next_retry_at, created_at, updated_at
            ) VALUES
                (1, 1, 1, 1, 'failed', 't', 't', 't'),
                (2, 1, 1, NULL, 'failed', 'u', 't', 't'),
                (3, 1, 1, NULL, 'succeeded', 'v', 't', 't'),
                (100, 1, 1, NULL, 'failed', NULL, 't', 't');
            DELETE FROM download_tasks WHERE id = 100;
        """)
        root = connection.execute(
            "SELECT rootpage FROM sqlite_schema WHERE name = 'download_tasks'"
        ).fetchone()

    command.upgrade(config, "0003")
    with closing(sqlite3.connect(db_path)) as connection, connection:
        assert connection.execute(
            "SELECT rootpage FROM sqlite_schema WHERE name = 'download_tasks'"
        ).fetchone() == root
        connection.execute("PRAGMA foreign_keys = ON")
        assert connection.execute(
            "SELECT id, account_id, next_retry_at FROM download_tasks ORDER BY id"
        ).fetchall() == [(1, 1, None), (2, None, "u"), (3, None, None)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute(
            "SELECT account_id, work_id, last_seen_job_id FROM work_relations"
        ).fetchall() == [(1, 1, 1)]
        assert connection.execute(
            "SELECT on_delete FROM pragma_foreign_key_list('download_tasks') WHERE [from] = 'account_id'"
        ).fetchone() == ("SET NULL",)
        assert connection.execute(
            "SELECT on_delete FROM pragma_foreign_key_list('notification_channels') WHERE [from] = 'account_id'"
        ).fetchone() == ("RESTRICT",)
        assert connection.execute(
            'SELECT name, "desc" FROM pragma_index_xinfo(\'idx_download_tasks_account_id\') WHERE "key" = 1'
        ).fetchall() == [("account_id", 0), ("id", 1)]
        indexes = {
            name for name, in connection.execute("SELECT name FROM sqlite_schema WHERE type = 'index'")
        }
        assert {"uq_download_tasks_scheduled_asset", "uq_sync_jobs_active_auto_retry"} <= indexes
        with pytest.raises(sqlite3.IntegrityError, match="download_tasks.asset_id"):
            connection.execute("UPDATE download_tasks SET next_retry_at = 't' WHERE id = 1")
        connection.execute(
            "INSERT INTO sync_jobs(account_id, scope, mode, trigger, created_at) "
            "VALUES (1, 'retry_downloads', 'single', 'scheduled', 't')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="sync_jobs.account_id"):
            connection.execute(
                "INSERT INTO sync_jobs(account_id, scope, mode, trigger, status, created_at) "
                "VALUES (1, 'retry_downloads', 'single', 'scheduled', 'running', 't')"
            )
        connection.execute(
            "INSERT INTO accounts(id, label, created_at, updated_at) VALUES (2, 'Channel only', 't', 't')"
        )
        connection.execute(
            "INSERT INTO notification_channels(name, channel_type, enabled, account_id, created_at, updated_at) "
            "VALUES ('Fixture', 'webhook', 0, 2, 't', 't')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
            connection.execute("DELETE FROM accounts WHERE id = 2")
        connection.execute("UPDATE accounts SET archived_at = 't' WHERE id = 1")

    with pytest.raises(RuntimeError, match="Restore archived accounts"):
        command.downgrade(config, "0002")
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("UPDATE accounts SET archived_at = NULL WHERE id = 1")
    command.downgrade(config, "0002")
    with closing(sqlite3.connect(db_path)) as connection, connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == ("0002",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("SELECT id, job_id FROM download_tasks ORDER BY id").fetchall() == [
            (1, 1), (2, None), (3, None),
        ]
        new = connection.execute("""
            INSERT INTO download_tasks(work_id, asset_id, status, created_at, updated_at)
            VALUES (1, 1, 'failed', 't', 't') RETURNING id
        """).fetchone()
        assert new == (101,)
        assert {row[1] for row in connection.execute("PRAGMA index_list('download_tasks')")} == {
            "idx_download_tasks_queue", "uq_download_tasks_active_asset",
        }

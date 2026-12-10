"""Add account archival, notification channels, and download retry ownership."""

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_INDEXES = (
    ("idx_accounts_archived_at", "accounts", ["archived_at", "id"], None, False),
    (
        "idx_download_tasks_account_id",
        "download_tasks",
        ["account_id", sa.text("id DESC")],
        "account_id IS NOT NULL",
        False,
    ),
    (
        "idx_download_tasks_job_id",
        "download_tasks",
        ["job_id", "status", "id"],
        "job_id IS NOT NULL",
        False,
    ),
    (
        "idx_download_tasks_retry_due",
        "download_tasks",
        ["next_retry_at", "id"],
        "status IN ('failed', 'url_expired') AND next_retry_at IS NOT NULL",
        False,
    ),
    (
        "uq_download_tasks_scheduled_asset",
        "download_tasks",
        ["asset_id"],
        "next_retry_at IS NOT NULL",
        True,
    ),
    (
        "uq_sync_jobs_active_auto_retry",
        "sync_jobs",
        ["account_id"],
        "status IN ('queued', 'running') AND scope = 'retry_downloads' AND trigger = 'scheduled'",
        True,
    ),
    ("idx_sync_jobs_account_id", "sync_jobs", ["account_id", sa.text("id DESC")], None, False),
    (
        "idx_work_relations_work",
        "work_relations",
        ["work_id", "account_id", "source_type", "state"],
        None,
        False,
    ),
    (
        "idx_collection_items_work",
        "collection_items",
        ["work_id", "collection_id", "state"],
        None,
        False,
    ),
    (
        "idx_system_events_account_id",
        "system_events",
        ["account_id", sa.text("id DESC")],
        "account_id IS NOT NULL",
        False,
    ),
    (
        "idx_system_events_account_unack",
        "system_events",
        ["account_id", sa.text("id DESC")],
        "acknowledged_at IS NULL AND level IN ('warning', 'error') AND account_id IS NOT NULL",
        False,
    ),
)


def upgrade() -> None:
    op.add_column("accounts", sa.Column("archived_at", sa.Text()))
    op.execute(
        "ALTER TABLE download_tasks ADD COLUMN account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL"
    )
    op.add_column("download_tasks", sa.Column("error_code", sa.Text()))
    op.execute(
        "UPDATE download_tasks SET account_id = (SELECT sync_jobs.account_id FROM sync_jobs "
        "WHERE sync_jobs.id = download_tasks.job_id) WHERE job_id IS NOT NULL AND account_id IS NULL"
    )
    op.execute(
        "UPDATE download_tasks SET next_retry_at = NULL WHERE next_retry_at IS NOT NULL "
        "AND status NOT IN ('failed', 'url_expired')"
    )
    op.execute(
        "UPDATE download_tasks SET next_retry_at = NULL WHERE next_retry_at IS NOT NULL AND "
        "id NOT IN (SELECT max(id) FROM download_tasks WHERE next_retry_at IS NOT NULL GROUP BY asset_id)"
    )
    for name, table, columns, where, unique in _INDEXES:
        op.create_index(
            name, table, columns, unique=unique, sqlite_where=sa.text(where) if where else None
        )

    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("channel_type", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Integer(), server_default="1", nullable=False),
        sa.Column("config_enc", sa.Text()),
        sa.Column("config_meta_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("levels_json", sa.Text(), server_default='["warning","error"]', nullable=False),
        sa.Column(
            "categories_json",
            sa.Text(),
            server_default='["auth","verification","sync","download"]',
            nullable=False,
        ),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="RESTRICT")),
        sa.Column("cooldown_seconds", sa.Integer(), server_default="300", nullable=False),
        sa.Column("last_attempt_at", sa.Text()),
        sa.Column("last_sent_at", sa.Text()),
        sa.Column("last_status", sa.Text()),
        sa.Column("last_error_code", sa.Text()),
        sa.Column("last_error", sa.Text()),
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "channel_type IN ('webhook', 'bark', 'telegram', 'feishu', 'wecom')",
            name="ck_channel_type",
        ),
        sa.CheckConstraint("enabled IN (0, 1)", name="ck_notification_enabled"),
        sa.CheckConstraint("enabled = 0 OR config_enc IS NOT NULL", name="ck_notification_config"),
        sa.CheckConstraint("cooldown_seconds BETWEEN 0 AND 86400", name="ck_notification_cooldown"),
        sa.CheckConstraint(
            "last_status IS NULL OR last_status IN ('succeeded', 'failed')",
            name="ck_notification_status",
        ),
        sa.CheckConstraint("consecutive_failures >= 0", name="ck_notification_failures"),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_notification_channels_enabled", "notification_channels", ["enabled", "id"])
    op.create_index(
        "idx_notification_channels_account",
        "notification_channels",
        ["account_id"],
        sqlite_where=sa.text("account_id IS NOT NULL"),
    )


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("Revision 0003 requires an online downgrade")
    bind = op.get_bind()
    if (
        bind.scalar(sa.text("SELECT id FROM accounts WHERE archived_at IS NOT NULL LIMIT 1"))
        is not None
    ):
        raise RuntimeError("Restore archived accounts before downgrading revision 0003")

    op.drop_table("notification_channels")
    for name, table, _, _, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table)

    # The table has no incoming foreign keys. Preserve its AUTOINCREMENT high-water mark.
    op.create_table(
        "_download_tasks_new",
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("sync_jobs.id", ondelete="SET NULL")),
        sa.Column(
            "work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "asset_id",
            sa.Integer(),
            sa.ForeignKey("media_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("bytes_downloaded", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bytes_total", sa.Integer()),
        sa.Column("next_retry_at", sa.Text()),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text()),
        sa.Column("finished_at", sa.Text()),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'url_expired', 'canceled')",
            name="ck_status",
        ),
        sqlite_autoincrement=True,
    )
    table = "download_tasks"
    new = "_download_tasks_new"
    columns = (
        "job_id, work_id, asset_id, status, attempt_count, max_attempts, bytes_downloaded, bytes_total, "
        "next_retry_at, last_error, created_at, started_at, finished_at, updated_at, id"
    )
    op.execute(f"INSERT INTO {new} ({columns}) SELECT {columns} FROM {table}")
    op.execute(
        f"INSERT INTO sqlite_sequence(name, seq) SELECT '{new}', seq FROM sqlite_sequence "
        f"WHERE name = '{table}' AND NOT EXISTS "
        f"(SELECT 1 FROM sqlite_sequence WHERE name = '{new}')"
    )
    op.execute(
        f"UPDATE sqlite_sequence SET seq = max(seq, coalesce("
        f"(SELECT seq FROM sqlite_sequence WHERE name = '{table}'), 0)) WHERE name = '{new}'"
    )
    op.drop_table(table)
    op.rename_table(new, table)
    op.create_index("idx_download_tasks_queue", table, ["status", "next_retry_at", "id"])
    op.create_index(
        "uq_download_tasks_active_asset",
        table,
        ["asset_id"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_column("accounts", "archived_at")

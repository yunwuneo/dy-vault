"""Add external storage migration records."""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storage_migrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("target_path", sa.Text(), nullable=False),
        sa.Column("source_policy", sa.Text(), nullable=False, server_default="keep_source"),
        sa.Column("conflict_policy", sa.Text(), nullable=False, server_default="abort"),
        sa.Column("verify_readback", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("allow_missing_source_files", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("same_filesystem", sa.Integer(), nullable=True),
        sa.Column("target_vault_id", sa.Text(), nullable=True),
        sa.Column("current_stage", sa.Text(), nullable=True),
        sa.Column("works_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("works_processed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("works_copied", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("works_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("works_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("orphan_works_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("files_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("files_copied", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("files_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("files_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bytes_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bytes_copied", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bytes_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("bytes_verified", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cleanup_files_deleted", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cleanup_files_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cleanup_files_failed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cleanup_bytes_freed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failures_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("failures_truncated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("manifest_rel_name", sa.Text(), nullable=True),
        sa.Column("manifest_sha256", sa.Text(), nullable=True),
        sa.Column("cleanup_status", sa.Text(), nullable=False, server_default="not_requested"),
        sa.Column("cleanup_failures_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("cleanup_error_message", sa.Text(), nullable=True),
        sa.Column("cleanup_started_at", sa.Text(), nullable=True),
        sa.Column("cleanup_finished_at", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.Text(), nullable=False),
        sa.Column("switched_at", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "mode IN ('migrate', 'switch_only')",
            name="ck_storage_migrations_mode",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'switching', 'succeeded', 'failed', 'canceled', 'interrupted')",
            name="ck_storage_migrations_status",
        ),
        sa.CheckConstraint(
            "length(source_path) > 0 AND length(target_path) > 0 "
            "AND source_path != target_path",
            name="ck_storage_migrations_paths",
        ),
        sa.CheckConstraint(
            "source_policy IN ('keep_source', 'delete_source')",
            name="ck_storage_migrations_source_policy",
        ),
        sa.CheckConstraint(
            "conflict_policy IN ('abort', 'skip')",
            name="ck_storage_migrations_conflict_policy",
        ),
        sa.CheckConstraint(
            "verify_readback IN (0, 1)",
            name="ck_storage_migrations_verify_readback",
        ),
        sa.CheckConstraint(
            "allow_missing_source_files IN (0, 1)",
            name="ck_storage_migrations_allow_missing_source_files",
        ),
        sa.CheckConstraint(
            "same_filesystem IS NULL OR same_filesystem IN (0, 1)",
            name="ck_storage_migrations_same_filesystem",
        ),
        sa.CheckConstraint(
            "works_total >= 0",
            name="ck_storage_migrations_works_total",
        ),
        sa.CheckConstraint(
            "works_processed >= 0",
            name="ck_storage_migrations_works_processed",
        ),
        sa.CheckConstraint(
            "works_copied >= 0",
            name="ck_storage_migrations_works_copied",
        ),
        sa.CheckConstraint(
            "works_skipped >= 0",
            name="ck_storage_migrations_works_skipped",
        ),
        sa.CheckConstraint(
            "works_failed >= 0",
            name="ck_storage_migrations_works_failed",
        ),
        sa.CheckConstraint(
            "orphan_works_count >= 0",
            name="ck_storage_migrations_orphan_works_count",
        ),
        sa.CheckConstraint(
            "files_total >= 0",
            name="ck_storage_migrations_files_total",
        ),
        sa.CheckConstraint(
            "files_copied >= 0",
            name="ck_storage_migrations_files_copied",
        ),
        sa.CheckConstraint(
            "files_skipped >= 0",
            name="ck_storage_migrations_files_skipped",
        ),
        sa.CheckConstraint(
            "files_failed >= 0",
            name="ck_storage_migrations_files_failed",
        ),
        sa.CheckConstraint(
            "bytes_total >= 0",
            name="ck_storage_migrations_bytes_total",
        ),
        sa.CheckConstraint(
            "bytes_copied >= 0",
            name="ck_storage_migrations_bytes_copied",
        ),
        sa.CheckConstraint(
            "bytes_skipped >= 0",
            name="ck_storage_migrations_bytes_skipped",
        ),
        sa.CheckConstraint(
            "bytes_verified >= 0",
            name="ck_storage_migrations_bytes_verified",
        ),
        sa.CheckConstraint(
            "cleanup_files_deleted >= 0",
            name="ck_storage_migrations_cleanup_files_deleted",
        ),
        sa.CheckConstraint(
            "cleanup_files_skipped >= 0",
            name="ck_storage_migrations_cleanup_files_skipped",
        ),
        sa.CheckConstraint(
            "cleanup_files_failed >= 0",
            name="ck_storage_migrations_cleanup_files_failed",
        ),
        sa.CheckConstraint(
            "cleanup_bytes_freed >= 0",
            name="ck_storage_migrations_cleanup_bytes_freed",
        ),
        sa.CheckConstraint(
            "failures_truncated IN (0, 1)",
            name="ck_storage_migrations_failures_truncated",
        ),
        sa.CheckConstraint(
            "manifest_rel_name IS NULL OR manifest_rel_name LIKE 'mig_%.jsonl'",
            name="ck_storage_migrations_manifest_rel_name",
        ),
        sa.CheckConstraint(
            "cleanup_status IN ('not_requested', 'pending', 'running', 'succeeded', "
            "'partial', 'failed', 'interrupted')",
            name="ck_storage_migrations_cleanup_status",
        ),
        sa.CheckConstraint(
            "mode != 'switch_only' OR "
            "(source_policy = 'keep_source' AND cleanup_status = 'not_requested')",
            name="ck_storage_migrations_switch_only",
        ),
        sa.CheckConstraint(
            "status = 'succeeded' OR cleanup_status = 'not_requested'",
            name="ck_storage_migrations_cleanup_requires_switch",
        ),
        sa.CheckConstraint(
            "(status = 'succeeded' AND switched_at IS NOT NULL) OR "
            "(status != 'succeeded' AND switched_at IS NULL)",
            name="ck_storage_migrations_switched_at",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "uq_storage_migrations_active", "storage_migrations", [sa.literal_column("(1)")],
        unique=True, sqlite_where=sa.text("status IN ('running', 'switching')"),
    )
    op.create_index(
        "uq_storage_migrations_active_cleanup", "storage_migrations", [sa.literal_column("(1)")],
        unique=True, sqlite_where=sa.text("cleanup_status = 'running'"),
    )
    op.create_index(
        "idx_storage_migrations_created", "storage_migrations", [sa.literal_column("id DESC")],
    )
    op.create_index(
        "idx_storage_migrations_status", "storage_migrations", ["status", sa.literal_column("id DESC")],
    )


def downgrade() -> None:
    op.drop_table("storage_migrations")

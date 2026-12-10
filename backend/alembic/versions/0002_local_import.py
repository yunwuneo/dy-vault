"""Add local import and accountless work relations.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _replace(table: str, columns: str) -> None:
    # Preserve the high-water mark when the largest original row has been deleted.
    new = f"_{table}_new"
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


def _relations(local: bool) -> None:
    sources = ("like", "bookmark", "manual_url")
    if local:
        sources += ("local_import",)
        scope = sa.CheckConstraint(
            "(source_type = 'local_import' AND account_id IS NULL) OR "
            "(source_type != 'local_import' AND account_id IS NOT NULL)",
            name="ck_work_relations_account_scope",
        )
    else:
        scope = sa.UniqueConstraint("account_id", "work_id", "source_type")
    op.create_table(
        "_work_relations_new",
        sa.Column("account_id", sa.Integer(), nullable=local),
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("sort_position", sa.Integer(), nullable=True),
        sa.Column("source_input_url", sa.Text(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="present", nullable=False),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_job_id", sa.Integer(), nullable=True),
        sa.Column("removed_at", sa.Text(), nullable=True),
        sa.CheckConstraint(f"source_type IN {sources!r}", name="ck_source_type"),
        sa.CheckConstraint("state IN ('present', 'removed_from_source')", name="ck_state"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        scope,
        sqlite_autoincrement=True,
    )
    _replace(
        "work_relations",
        "id, account_id, work_id, source_type, sort_position, source_input_url, "
        "state, first_seen_at, last_seen_at, last_seen_job_id, removed_at",
    )
    op.create_index(
        "idx_work_relations_feed",
        "work_relations",
        [
            "account_id",
            "source_type",
            "state",
            sa.text("first_seen_at DESC"),
            sa.text("work_id DESC"),
        ],
    )
    op.create_index(
        "idx_work_relations_order",
        "work_relations",
        [
            "account_id",
            "source_type",
            "state",
            sa.text("sort_position ASC"),
            sa.text("work_id DESC"),
        ],
    )
    if local:
        op.create_index(
            "uq_work_relations_account_source",
            "work_relations",
            ["account_id", "work_id", "source_type"],
            unique=True,
            sqlite_where=sa.text("account_id IS NOT NULL"),
        )
        op.create_index(
            "uq_work_relations_global_source",
            "work_relations",
            ["work_id", "source_type"],
            unique=True,
            sqlite_where=sa.text("account_id IS NULL"),
        )
        op.create_index(
            "idx_work_relations_local_feed",
            "work_relations",
            ["source_type", "state", sa.text("first_seen_at DESC"), sa.text("work_id DESC")],
            sqlite_where=sa.text("account_id IS NULL"),
        )


def _events(local: bool) -> None:
    categories = ("auth", "verification", "sync", "download", "availability", "system")
    if local:
        categories += ("import",)
    op.create_table(
        "_system_events_new",
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("work_id", sa.Integer(), nullable=True),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=True),
        sa.Column("acknowledged_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            f"category IN {categories!r}",
            name="ck_category",
        ),
        sa.CheckConstraint("level IN ('info', 'warning', 'error')", name="ck_level"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    _replace(
        "system_events",
        "id, account_id, job_id, work_id, level, category, code, message, "
        "detail_json, acknowledged_at, created_at",
    )
    event_order = [sa.text("created_at DESC"), sa.text("id DESC")]
    op.create_index("idx_system_events_created", "system_events", event_order)
    op.create_index(
        "idx_system_events_unacknowledged",
        "system_events",
        event_order,
        sqlite_where=sa.text("acknowledged_at IS NULL AND level IN ('warning', 'error')"),
    )


def upgrade() -> None:
    op.add_column(
        "works",
        sa.Column(
            "has_import_source",
            sa.Integer(),
            sa.CheckConstraint("has_import_source IN (0, 1)", name="ck_works_has_import_source"),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_index(
        "idx_media_assets_ready_sha256",
        "media_assets",
        ["sha256"],
        sqlite_where=sa.text("status = 'ready' AND sha256 IS NOT NULL"),
    )
    _relations(local=True)
    _events(local=True)
    _import_tables()


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("Downgrade requires an online check for local import data")
    db = op.get_bind()
    if db.exec_driver_sql(
        r"SELECT 1 FROM works WHERE aweme_id LIKE 'local\_%' ESCAPE '\' LIMIT 1"
    ).first():
        raise RuntimeError("Cannot downgrade a database containing local work IDs")
    if db.exec_driver_sql(
        "SELECT 1 FROM work_relations WHERE account_id IS NULL LIMIT 1"
    ).first() or (
        db.exec_driver_sql("SELECT 1 FROM system_events WHERE category = 'import' LIMIT 1").first()
    ):
        raise RuntimeError(
            "Cannot downgrade a database containing local import relations or events"
        )
    for table in ("import_items", "import_staging_files", "import_batches"):
        op.drop_table(table)
    _events(local=False)
    _relations(local=False)
    op.drop_index("idx_media_assets_ready_sha256", table_name="media_assets")
    op.drop_column("works", "has_import_source")


def _import_tables() -> None:
    op.create_table(
        "import_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="uploading"),
        sa.Column("source_subpath", sa.Text()),
        sa.Column("recursive", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("note", sa.Text()),
        sa.Column("staging_rel_dir", sa.Text()),
        *(
            sa.Column(name, sa.Integer(), nullable=False, server_default="0")
            for name in (
                "uploaded_files",
                "uploaded_bytes",
                "scanned_entries",
                "scanned_files",
                "ignored_files",
                "preview_truncated",
                "items_total",
                "items_new",
                "items_merge",
                "items_duplicate",
                "items_conflict",
                "items_error",
                "items_selected",
                "items_processed",
                "items_imported",
                "items_merged",
                "items_skipped",
                "items_failed",
                "bytes_total",
                "bytes_copied",
            )
        ),
        *(
            sa.Column(name, sa.Text())
            for name in (
                "truncation_reason",
                "current_stage",
                "current_label",
                "error_code",
                "error_message",
                "expires_at",
                "started_at",
                "finished_at",
            )
        ),
        sa.Column("warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("mode IN ('upload', 'directory')", name="ck_import_batches_mode"),
        sa.CheckConstraint(
            "status IN ('uploading', 'scanning', 'preview_ready', 'queued', 'running', 'succeeded', "
            "'partial_succeeded', 'failed', 'canceled', 'expired')",
            name="ck_import_batches_status",
        ),
        sa.CheckConstraint(
            "(mode = 'directory' AND source_subpath IS NOT NULL AND staging_rel_dir IS NULL) OR "
            "(mode = 'upload' AND source_subpath IS NULL)",
            name="ck_import_batches_mode_path",
        ),
        sa.CheckConstraint("recursive IN (0, 1)", name="ck_import_batches_recursive"),
        sa.CheckConstraint("preview_truncated IN (0, 1)", name="ck_import_batches_truncated"),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "idx_import_batches_status_created",
        "import_batches",
        ["status", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_import_batches_expires",
        "import_batches",
        ["expires_at"],
        sqlite_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_index(
        "uq_import_batches_active_scan",
        "import_batches",
        [sa.text("(1)")],
        unique=True,
        sqlite_where=sa.text("status = 'scanning'"),
    )
    op.create_index(
        "uq_import_batches_active_commit",
        "import_batches",
        [sa.text("(1)")],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_table(
        "import_staging_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.Integer(),
            sa.ForeignKey("import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("blob_name", sa.Text(), nullable=False),
        sa.Column("rel_path", sa.Text(), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("last_modified_ms", sa.Integer()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_import_staging_files_size"),
        sa.UniqueConstraint("batch_id", "blob_name"),
        sa.UniqueConstraint("batch_id", "rel_path"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "import_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.Integer(),
            sa.ForeignKey("import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("detected_aweme_id", sa.Text()),
        sa.Column("effective_aweme_id", sa.Text()),
        sa.Column("id_source", sa.Text()),
        sa.Column("is_local_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detected_format", sa.Text(), nullable=False),
        sa.Column("confidence", sa.REAL(), nullable=False, server_default="0.0"),
        sa.Column("work_type", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("match_status", sa.Text(), nullable=False),
        sa.Column("match_reason", sa.Text()),
        sa.Column("matched_work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="SET NULL")),
        sa.Column("selected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("commit_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column(
            "committed_work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="SET NULL")
        ),
        sa.Column("display_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("author_nickname", sa.Text(), nullable=False, server_default=""),
        sa.Column("published_at", sa.Text()),
        sa.Column("total_source_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("primary_sha256", sa.Text()),
        sa.Column("parsed_metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("overrides_json", sa.Text()),
        sa.Column("files_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("diff_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("error_code", sa.Text()),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "detected_format IN ('dy_vault', 'douyin_raw', 'ytdlp_info', 'flat_json', 'nfo_xml', "
            "'sidecar_txt', 'pure_media', 'unknown')",
            name="ck_detected_format",
        ),
        sa.CheckConstraint(
            "work_type IN ('video', 'image_album', 'live_album', 'unknown')",
            name="ck_work_type",
        ),
        sa.CheckConstraint(
            "match_status IN ('new', 'merge_missing', 'duplicate_skip', 'conflict', 'error')",
            name="ck_match_status",
        ),
        sa.CheckConstraint(
            "commit_status IN ('pending', 'running', 'imported', 'merged', 'skipped', 'failed', 'canceled')",
            name="ck_commit_status",
        ),
        sa.CheckConstraint("is_local_id IN (0, 1)", name="ck_import_items_local_id"),
        sa.CheckConstraint("confidence BETWEEN 0.0 AND 1.0", name="ck_import_items_confidence"),
        sa.CheckConstraint("selected IN (0, 1)", name="ck_import_items_selected"),
        sa.CheckConstraint(
            "selected = 0 OR match_status NOT IN ('conflict', 'error')",
            name="ck_import_items_selectable",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index("idx_import_items_batch_order", "import_items", ["batch_id", "id"])
    op.create_index(
        "idx_import_items_batch_match", "import_items", ["batch_id", "match_status", "id"]
    )
    op.create_index(
        "idx_import_items_batch_commit",
        "import_items",
        ["batch_id", "selected", "commit_status", "id"],
    )
    op.create_index(
        "idx_import_items_batch_aweme",
        "import_items",
        ["batch_id", "effective_aweme_id"],
        sqlite_where=sa.text("effective_aweme_id IS NOT NULL"),
    )

"""Add creator subscriptions and smart import schema.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

OLD_LIST_SCOPES = ("all", "like", "bookmark", "collections", "single_collection")
LIST_SCOPES = (*OLD_LIST_SCOPES, "creators", "single_creator")
OLD_CHANGE_ENTITIES = ("work", "work_relation", "collection", "collection_item")


def _require_rebuild() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("Revision 0004 requires an online migration")
    if op.get_bind().scalar(sa.text("PRAGMA foreign_keys")) != 0:
        raise RuntimeError("Revision 0004 requires PRAGMA foreign_keys=OFF during table rebuild")


def _replace(table: str, columns: str) -> None:
    # Keep the original table name in inbound FKs and preserve AUTOINCREMENT.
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


def _create_creators() -> None:
    op.create_table(
        "creators",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.Text(), server_default="douyin", nullable=False),
        sa.Column("sec_uid", sa.Text(), nullable=True),
        sa.Column("uid", sa.Text(), nullable=True),
        sa.Column("unique_id", sa.Text(), nullable=True),
        sa.Column("nickname", sa.Text(), nullable=False),
        sa.Column("normalized_nickname", sa.Text(), nullable=False),
        sa.Column("signature", sa.Text(), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="active", nullable=False),
        sa.Column("upstream_status", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("sync_enabled", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_private", sa.Integer(), server_default="0", nullable=False),
        sa.Column("reported_aweme_count", sa.Integer(), nullable=True),
        sa.Column("follower_count", sa.Integer(), nullable=True),
        sa.Column("raw_meta_json", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("profile_synced_at", sa.Text(), nullable=True),
        sa.Column("unsubscribed_at", sa.Text(), nullable=True),
        sa.Column("merged_into_creator_id", sa.Integer(), nullable=True),
        sa.Column("merged_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "(state = 'merged' AND merged_into_creator_id IS NOT NULL AND merged_at IS NOT NULL AND sec_uid IS NULL AND sync_enabled = 0) OR (state != 'merged' AND merged_into_creator_id IS NULL AND merged_at IS NULL)",
            name="ck_creators_merged",
        ),
        sa.CheckConstraint(
            "(state = 'unsubscribed' AND unsubscribed_at IS NOT NULL AND sync_enabled = 0) OR (state != 'unsubscribed' AND unsubscribed_at IS NULL)",
            name="ck_creators_unsubscribed",
        ),
        sa.CheckConstraint(
            "origin IN ('manual_url', 'following', 'local_import')", name="ck_origin"
        ),
        sa.CheckConstraint("state IN ('active', 'unsubscribed', 'merged')", name="ck_state"),
        sa.CheckConstraint(
            "upstream_status IN ('unknown', 'normal', 'private', 'banned', 'not_found')",
            name="ck_upstream_status",
        ),
        sa.CheckConstraint(
            "(reported_aweme_count IS NULL OR reported_aweme_count >= 0) AND (follower_count IS NULL OR follower_count >= 0)",
            name="ck_creators_counts_nonneg",
        ),
        sa.CheckConstraint("is_private IN (0, 1)", name="ck_creators_is_private"),
        sa.CheckConstraint(
            "length(trim(nickname)) > 0 AND length(trim(normalized_nickname)) > 0",
            name="ck_creators_nickname_nonempty",
        ),
        sa.CheckConstraint(
            "merged_into_creator_id IS NULL OR merged_into_creator_id != id",
            name="ck_creators_no_self_merge",
        ),
        sa.CheckConstraint(
            "sec_uid IS NOT NULL OR sync_enabled = 0", name="ck_creators_local_sync_disabled"
        ),
        sa.CheckConstraint("sync_enabled IN (0, 1)", name="ck_creators_sync_enabled"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["merged_into_creator_id"], ["creators.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "idx_creators_account_norm_nick",
        "creators",
        ["account_id", "normalized_nickname"],
        unique=False,
    )
    op.create_index(
        "idx_creators_account_state",
        "creators",
        ["account_id", "state", "sync_enabled", "id"],
        unique=False,
    )
    op.create_index(
        "idx_creators_merged_into",
        "creators",
        ["merged_into_creator_id"],
        unique=False,
        sqlite_where=sa.text("merged_into_creator_id IS NOT NULL"),
    )
    op.create_index(
        "uq_creators_account_local_nickname",
        "creators",
        ["account_id", "platform", "normalized_nickname"],
        unique=True,
        sqlite_where=sa.text("sec_uid IS NULL AND state != 'merged'"),
    )
    op.create_index(
        "uq_creators_account_sec_uid",
        "creators",
        ["account_id", "platform", "sec_uid"],
        unique=True,
        sqlite_where=sa.text("sec_uid IS NOT NULL"),
    )


def _create_creator_works() -> None:
    op.create_table(
        "creator_works",
        sa.Column("creator_id", sa.Integer(), nullable=False),
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("has_remote_source", sa.Integer(), server_default="0", nullable=False),
        sa.Column("has_local_source", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_pinned", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sort_position", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="present", nullable=False),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_job_id", sa.Integer(), nullable=True),
        sa.Column("removed_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "has_remote_source = 1 OR (state = 'present' AND removed_at IS NULL AND last_seen_job_id IS NULL AND is_pinned = 0 AND sort_position IS NULL)",
            name="ck_creator_works_local_immutable_state",
        ),
        sa.CheckConstraint("state IN ('present', 'removed_from_source')", name="ck_state"),
        sa.CheckConstraint("has_local_source IN (0, 1)", name="ck_creator_works_local"),
        sa.CheckConstraint(
            "has_remote_source = 1 OR has_local_source = 1", name="ck_creator_works_origin"
        ),
        sa.CheckConstraint("has_remote_source IN (0, 1)", name="ck_creator_works_remote"),
        sa.CheckConstraint("is_pinned IN (0, 1)", name="ck_creator_works_pinned"),
        sa.ForeignKeyConstraint(["creator_id"], ["creators.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("creator_id", "work_id"),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "idx_creator_works_list",
        "creator_works",
        [
            "creator_id",
            "state",
            sa.literal_column("sort_position ASC"),
            sa.literal_column("first_seen_at DESC"),
            sa.literal_column("work_id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "idx_creator_works_remote_present",
        "creator_works",
        ["creator_id", "work_id"],
        unique=False,
        sqlite_where=sa.text("has_remote_source = 1 AND state = 'present'"),
    )
    op.create_index(
        "idx_creator_works_work",
        "creator_works",
        ["work_id", "creator_id", "has_remote_source", "state"],
        unique=False,
    )


def _rebuild_sync_jobs(extended: bool) -> None:
    scopes = LIST_SCOPES if extended else OLD_LIST_SCOPES
    job_scopes = (*scopes, "manual_url", "retry_downloads")
    op.create_table(
        "_sync_jobs_new",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("target_ref", sa.Text(), nullable=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("pages_fetched", sa.Integer(), server_default="0", nullable=False),
        sa.Column("works_seen", sa.Integer(), server_default="0", nullable=False),
        sa.Column("works_created", sa.Integer(), server_default="0", nullable=False),
        sa.Column("works_updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("works_disappeared", sa.Integer(), server_default="0", nullable=False),
        sa.Column("assets_downloaded", sa.Integer(), server_default="0", nullable=False),
        sa.Column("assets_failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("current_stage", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint("mode IN ('incremental', 'deep', 'single')", name="ck_mode"),
        sa.CheckConstraint(f"scope IN {job_scopes!r}", name="ck_scope"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'paused_auth', 'paused_verification', 'succeeded', 'partial_succeeded', 'failed', 'canceled')",
            name="ck_status",
        ),
        sa.CheckConstraint(
            "trigger IN ('scheduled', 'manual', 'startup_recovery')", name="ck_trigger"
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    _replace(
        "sync_jobs",
        "account_id, scope, target_ref, mode, trigger, status, pages_fetched, works_seen, "
        "works_created, works_updated, works_disappeared, assets_downloaded, assets_failed, "
        "current_stage, error_code, error_message, started_at, finished_at, created_at, id",
    )
    op.create_index(
        "idx_sync_jobs_account_created",
        "sync_jobs",
        ["account_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "idx_sync_jobs_account_id",
        "sync_jobs",
        ["account_id", sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index("idx_sync_jobs_status", "sync_jobs", ["status"], unique=False)
    op.create_index(
        "uq_sync_jobs_active_auto_retry",
        "sync_jobs",
        ["account_id"],
        unique=True,
        sqlite_where=sa.text(
            "status IN ('queued', 'running') AND scope = 'retry_downloads' AND trigger = 'scheduled'"
        ),
    )
    op.create_index(
        "uq_sync_jobs_active_list_account",
        "sync_jobs",
        ["account_id"],
        unique=True,
        sqlite_where=sa.text(f"status IN ('queued', 'running') AND scope IN {scopes!r}"),
    )


def _rebuild_change_log(extended: bool) -> None:
    entities = (
        (*OLD_CHANGE_ENTITIES, "creator", "creator_work") if extended else OLD_CHANGE_ENTITIES
    )
    op.create_table(
        "_change_log_new",
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("op", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.Text(), nullable=False),
        sa.CheckConstraint(f"entity_type IN {entities!r}", name="ck_entity_type"),
        sa.CheckConstraint("op IN ('upsert', 'state_changed', 'deleted')", name="ck_op"),
        sa.PrimaryKeyConstraint("seq"),
        sqlite_autoincrement=True,
    )
    _replace("change_log", "seq, entity_type, entity_id, op, changed_at")
    op.create_index(
        "idx_change_log_entity", "change_log", ["entity_type", "entity_id"], unique=False
    )


def _rebuild_import_batches(extended: bool) -> None:
    extra = (
        (
            sa.Column("target_mode", sa.Text(), server_default="library", nullable=False),
            sa.Column("target_account_id", sa.Integer(), nullable=True),
            sa.Column("creator_strategy", sa.Text(), nullable=True),
            sa.Column("default_creator_id", sa.Integer(), nullable=True),
            sa.Column("default_creator_name", sa.Text(), nullable=True),
            sa.Column("strip_upload_root", sa.Integer(), nullable=True),
            sa.CheckConstraint(
                "(target_mode = 'library' AND target_account_id IS NULL AND creator_strategy IS NULL AND default_creator_id IS NULL AND default_creator_name IS NULL AND strip_upload_root IS NULL) OR (target_mode = 'creator' AND target_account_id IS NOT NULL AND creator_strategy IS NOT NULL AND creator_strategy IN ('auto_dir', 'single_creator'))",
                name="ck_import_batches_creator_strategy",
            ),
            sa.CheckConstraint(
                "coalesce(creator_strategy = 'single_creator', 0) OR (default_creator_id IS NULL AND default_creator_name IS NULL)",
                name="ck_import_batches_default_creator",
            ),
            sa.CheckConstraint(
                "strip_upload_root IS NULL OR (mode = 'upload' AND creator_strategy = 'auto_dir' AND strip_upload_root IN (0, 1))",
                name="ck_import_batches_strip_upload_root",
            ),
            sa.CheckConstraint(
                "target_mode IN ('library', 'creator')", name="ck_import_batches_target_mode"
            ),
            sa.CheckConstraint(
                "NOT (default_creator_id IS NOT NULL AND default_creator_name IS NOT NULL)",
                name="ck_import_batches_default_creator_xor",
            ),
            sa.CheckConstraint(
                "default_creator_name IS NULL OR length(trim(default_creator_name)) > 0",
                name="ck_import_batches_default_creator_name",
            ),
            sa.ForeignKeyConstraint(["default_creator_id"], ["creators.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["target_account_id"], ["accounts.id"], ondelete="RESTRICT"),
        )
        if extended
        else ()
    )
    op.create_table(
        "_import_batches_new",
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="uploading", nullable=False),
        sa.Column("source_subpath", sa.Text(), nullable=True),
        sa.Column("recursive", sa.Integer(), server_default="1", nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("staging_rel_dir", sa.Text(), nullable=True),
        sa.Column("uploaded_files", sa.Integer(), server_default="0", nullable=False),
        sa.Column("uploaded_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("scanned_entries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("scanned_files", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ignored_files", sa.Integer(), server_default="0", nullable=False),
        sa.Column("preview_truncated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("truncation_reason", sa.Text(), nullable=True),
        sa.Column("items_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_new", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_merge", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_duplicate", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_conflict", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_error", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_selected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_processed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_imported", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_merged", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_skipped", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bytes_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bytes_copied", sa.Integer(), server_default="0", nullable=False),
        sa.Column("current_stage", sa.Text(), nullable=True),
        sa.Column("current_label", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=True),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "(mode = 'directory' AND source_subpath IS NOT NULL AND staging_rel_dir IS NULL) OR (mode = 'upload' AND source_subpath IS NULL)",
            name="ck_import_batches_mode_path",
        ),
        sa.CheckConstraint("mode IN ('upload', 'directory')", name="ck_import_batches_mode"),
        sa.CheckConstraint(
            "status IN ('uploading', 'scanning', 'preview_ready', 'queued', 'running', 'succeeded', 'partial_succeeded', 'failed', 'canceled', 'expired')",
            name="ck_import_batches_status",
        ),
        sa.CheckConstraint("preview_truncated IN (0, 1)", name="ck_import_batches_truncated"),
        sa.CheckConstraint("recursive IN (0, 1)", name="ck_import_batches_recursive"),
        sa.PrimaryKeyConstraint("id"),
        *extra,
        sqlite_autoincrement=True,
    )
    _replace(
        "import_batches",
        "mode, status, source_subpath, recursive, note, staging_rel_dir, uploaded_files, "
        "uploaded_bytes, scanned_entries, scanned_files, ignored_files, preview_truncated, "
        "truncation_reason, items_total, items_new, items_merge, items_duplicate, items_conflict,"
        " items_error, items_selected, items_processed, items_imported, items_merged, "
        "items_skipped, items_failed, bytes_total, bytes_copied, current_stage, current_label, "
        "error_code, error_message, warnings_json, expires_at, started_at, finished_at, "
        "created_at, updated_at, id",
    )
    op.create_index(
        "idx_import_batches_expires",
        "import_batches",
        ["expires_at"],
        unique=False,
        sqlite_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_index(
        "idx_import_batches_status_created",
        "import_batches",
        ["status", sa.literal_column("created_at DESC")],
        unique=False,
    )
    if extended:
        op.create_index(
            "idx_import_batches_target_account",
            "import_batches",
            ["target_account_id", sa.literal_column("id DESC")],
            unique=False,
            sqlite_where=sa.text("target_account_id IS NOT NULL"),
        )
    op.create_index(
        "uq_import_batches_active_commit",
        "import_batches",
        [sa.literal_column("(1)")],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        "uq_import_batches_active_scan",
        "import_batches",
        [sa.literal_column("(1)")],
        unique=True,
        sqlite_where=sa.text("status = 'scanning'"),
    )


def _rebuild_import_items(extended: bool) -> None:
    extra = (
        (
            sa.Column("detected_creator_source", sa.Text(), nullable=True),
            sa.Column("detected_creator_sec_uid", sa.Text(), nullable=True),
            sa.Column("detected_creator_name", sa.Text(), nullable=True),
            sa.Column("detected_creator_key", sa.Text(), nullable=True),
            sa.Column("creator_group_key", sa.Text(), nullable=True),
            sa.Column("creator_action", sa.Text(), nullable=True),
            sa.Column("target_creator_id", sa.Integer(), nullable=True),
            sa.Column("target_creator_name", sa.Text(), nullable=True),
            sa.Column("creator_override_json", sa.Text(), nullable=True),
            sa.CheckConstraint(
                "CASE creator_action WHEN 'match_existing' THEN target_creator_id IS NOT NULL AND target_creator_name IS NULL AND creator_group_key IS NOT NULL WHEN 'create_local' THEN target_creator_id IS NULL AND target_creator_name IS NOT NULL AND length(trim(target_creator_name)) > 0 AND creator_group_key IS NOT NULL WHEN 'unassigned' THEN target_creator_id IS NULL AND target_creator_name IS NULL AND creator_group_key IS NOT NULL AND creator_group_key = 'unassigned' ELSE creator_action IS NULL AND target_creator_id IS NULL AND target_creator_name IS NULL AND creator_group_key IS NULL END",
                name="ck_import_items_creator_target",
            ),
            sa.CheckConstraint(
                "creator_action IS NULL OR creator_action IN ('match_existing', 'create_local', 'unassigned')",
                name="ck_import_items_creator_action",
            ),
            sa.CheckConstraint(
                "detected_creator_source IS NULL OR detected_creator_source IN ('sidecar_sec_uid', 'sidecar_nickname', 'dir_sec_uid', 'dir_name', 'unassigned')",
                name="ck_import_items_creator_source",
            ),
            sa.CheckConstraint(
                "selected = 0 OR creator_action IS NULL OR creator_action != 'unassigned'",
                name="ck_import_items_creator_selectable",
            ),
            sa.ForeignKeyConstraint(["target_creator_id"], ["creators.id"], ondelete="RESTRICT"),
        )
        if extended
        else ()
    )
    op.create_table(
        "_import_items_new",
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("detected_aweme_id", sa.Text(), nullable=True),
        sa.Column("effective_aweme_id", sa.Text(), nullable=True),
        sa.Column("id_source", sa.Text(), nullable=True),
        sa.Column("is_local_id", sa.Integer(), server_default="0", nullable=False),
        sa.Column("detected_format", sa.Text(), nullable=False),
        sa.Column("confidence", sa.REAL(), server_default="0.0", nullable=False),
        sa.Column("work_type", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("match_status", sa.Text(), nullable=False),
        sa.Column("match_reason", sa.Text(), nullable=True),
        sa.Column("matched_work_id", sa.Integer(), nullable=True),
        sa.Column("selected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("commit_status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("committed_work_id", sa.Integer(), nullable=True),
        sa.Column("display_title", sa.Text(), server_default="", nullable=False),
        sa.Column("author_nickname", sa.Text(), server_default="", nullable=False),
        sa.Column("published_at", sa.Text(), nullable=True),
        sa.Column("total_source_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("primary_sha256", sa.Text(), nullable=True),
        sa.Column("parsed_metadata_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("overrides_json", sa.Text(), nullable=True),
        sa.Column("files_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("diff_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("warnings_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "commit_status IN ('pending', 'running', 'imported', 'merged', 'skipped', 'failed', 'canceled')",
            name="ck_commit_status",
        ),
        sa.CheckConstraint(
            "detected_format IN ('dy_vault', 'douyin_raw', 'ytdlp_info', 'flat_json', 'nfo_xml', 'sidecar_txt', 'pure_media', 'unknown')",
            name="ck_detected_format",
        ),
        sa.CheckConstraint(
            "match_status IN ('new', 'merge_missing', 'duplicate_skip', 'conflict', 'error')",
            name="ck_match_status",
        ),
        sa.CheckConstraint(
            "selected = 0 OR match_status NOT IN ('conflict', 'error')",
            name="ck_import_items_selectable",
        ),
        sa.CheckConstraint(
            "work_type IN ('video', 'image_album', 'live_album', 'unknown')", name="ck_work_type"
        ),
        sa.CheckConstraint("confidence BETWEEN 0.0 AND 1.0", name="ck_import_items_confidence"),
        sa.CheckConstraint("is_local_id IN (0, 1)", name="ck_import_items_local_id"),
        sa.CheckConstraint("selected IN (0, 1)", name="ck_import_items_selected"),
        sa.ForeignKeyConstraint(["batch_id"], ["import_batches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["committed_work_id"], ["works.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["matched_work_id"], ["works.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        *extra,
        sqlite_autoincrement=True,
    )
    _replace(
        "import_items",
        "batch_id, group_key, detected_aweme_id, effective_aweme_id, id_source, is_local_id, "
        "detected_format, confidence, work_type, match_status, match_reason, matched_work_id, "
        "selected, commit_status, committed_work_id, display_title, author_nickname, "
        "published_at, total_source_bytes, primary_sha256, parsed_metadata_json, overrides_json, "
        "files_json, diff_json, warnings_json, error_code, error_message, created_at, updated_at,"
        " id",
    )
    op.create_index(
        "idx_import_items_batch_aweme",
        "import_items",
        ["batch_id", "effective_aweme_id"],
        unique=False,
        sqlite_where=sa.text("effective_aweme_id IS NOT NULL"),
    )
    op.create_index(
        "idx_import_items_batch_commit",
        "import_items",
        ["batch_id", "selected", "commit_status", "id"],
        unique=False,
    )
    if extended:
        op.create_index(
            "idx_import_items_batch_creator_group",
            "import_items",
            ["batch_id", "creator_group_key", "id"],
            unique=False,
            sqlite_where=sa.text("creator_group_key IS NOT NULL"),
        )
    op.create_index(
        "idx_import_items_batch_match",
        "import_items",
        ["batch_id", "match_status", "id"],
        unique=False,
    )
    op.create_index(
        "idx_import_items_batch_order", "import_items", ["batch_id", "id"], unique=False
    )
    if extended:
        op.create_index(
            "idx_import_items_target_creator",
            "import_items",
            ["target_creator_id"],
            unique=False,
            sqlite_where=sa.text("target_creator_id IS NOT NULL"),
        )


def upgrade() -> None:
    _require_rebuild()
    _create_creators()
    _rebuild_sync_jobs(extended=True)
    _create_creator_works()
    _rebuild_import_batches(extended=True)
    _rebuild_import_items(extended=True)
    _rebuild_change_log(extended=True)


def downgrade() -> None:
    _require_rebuild()
    checks = (
        "SELECT 1 FROM creators",
        "SELECT 1 FROM creator_works",
        "SELECT 1 FROM sync_jobs WHERE scope IN ('creators', 'single_creator')",
        "SELECT 1 FROM sync_cursors WHERE scope_key LIKE 'creator:%'",
        "SELECT 1 FROM import_batches WHERE target_mode = 'creator'",
        "SELECT 1 FROM import_items WHERE detected_creator_source IS NOT NULL "
        "OR detected_creator_sec_uid IS NOT NULL OR detected_creator_name IS NOT NULL "
        "OR detected_creator_key IS NOT NULL OR creator_action IS NOT NULL "
        "OR creator_override_json IS NOT NULL",
        "SELECT 1 FROM accounts WHERE instr(sync_scopes_json, '\"creators\"') > 0",
        "SELECT 1 FROM change_log WHERE entity_type IN ('creator', 'creator_work')",
    )
    if any(op.get_bind().scalar(sa.text(query + " LIMIT 1")) for query in checks):
        raise RuntimeError("Cannot downgrade revision 0004 while creator data exists")
    op.drop_table("creator_works")
    op.drop_table("creators")
    _rebuild_import_items(extended=False)
    _rebuild_import_batches(extended=False)
    _rebuild_sync_jobs(extended=False)
    _rebuild_change_log(extended=False)

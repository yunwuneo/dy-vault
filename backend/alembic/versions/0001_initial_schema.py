"""Initial schema

Revision ID: 0001
"""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("platform", sa.Text(), server_default="douyin", nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("sec_uid", sa.Text(), nullable=True),
        sa.Column("uid", sa.Text(), nullable=True),
        sa.Column("nickname", sa.Text(), nullable=True),
        sa.Column("adapter_name", sa.Text(), server_default="f2", nullable=False),
        sa.Column("credentials_enc", sa.Text(), nullable=True),
        sa.Column("credentials_meta_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("credentials_updated_at", sa.Text(), nullable=True),
        sa.Column("auth_status", sa.Text(), server_default="unconfigured", nullable=False),
        sa.Column("auth_status_reason", sa.Text(), nullable=True),
        sa.Column("last_health_check_at", sa.Text(), nullable=True),
        sa.Column("cooldown_until", sa.Text(), nullable=True),
        sa.Column("sync_enabled", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "sync_scopes_json",
            sa.Text(),
            server_default='["like","bookmark","collections"]',
            nullable=False,
        ),
        sa.Column("poll_interval_minutes", sa.Integer(), server_default="120", nullable=False),
        sa.Column("deep_sync_interval_days", sa.Integer(), server_default="7", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "auth_status IN ('active', 'unconfigured', 'session_expired', 'verification_required', 'paused_manual', 'error')",
            name="ck_auth_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.create_index(
            "uq_accounts_platform_sec_uid",
            ["platform", "sec_uid"],
            unique=True,
            sqlite_where=sa.text("sec_uid IS NOT NULL"),
        )

    op.create_table(
        "api_keys",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_prefix", sa.Text(), nullable=False),
        sa.Column("key_hash_sha256", sa.Text(), nullable=False),
        sa.Column("last_used_at", sa.Text(), nullable=True),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash_sha256"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash_sha256", sa.Text(), nullable=False),
        sa.Column("password_fingerprint", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.Text(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash_sha256"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "change_log",
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("op", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "entity_type IN ('work', 'work_relation', 'collection', 'collection_item')",
            name="ck_entity_type",
        ),
        sa.CheckConstraint("op IN ('upsert', 'state_changed', 'deleted')", name="ck_op"),
        sa.PrimaryKeyConstraint("seq"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("change_log", schema=None) as batch_op:
        batch_op.create_index("idx_change_log_entity", ["entity_type", "entity_id"], unique=False)

    op.create_table(
        "works",
        sa.Column("platform", sa.Text(), server_default="douyin", nullable=False),
        sa.Column("aweme_id", sa.Text(), nullable=False),
        sa.Column("work_type", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("availability", sa.Text(), server_default="active", nullable=False),
        sa.Column("archive_status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("is_stub", sa.Integer(), server_default="0", nullable=False),
        sa.Column("desc_text", sa.Text(), server_default="", nullable=False),
        sa.Column("hashtags_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("hashtags_text", sa.Text(), server_default="", nullable=False),
        sa.Column("author_sec_uid", sa.Text(), nullable=True),
        sa.Column("author_uid", sa.Text(), nullable=True),
        sa.Column("author_unique_id", sa.Text(), nullable=True),
        sa.Column("author_nickname", sa.Text(), server_default="", nullable=False),
        sa.Column("author_signature", sa.Text(), nullable=True),
        sa.Column("music_id", sa.Text(), nullable=True),
        sa.Column("music_title", sa.Text(), nullable=True),
        sa.Column("music_author", sa.Text(), nullable=True),
        sa.Column("ip_label", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("image_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("live_photo_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("primary_width", sa.Integer(), nullable=True),
        sa.Column("primary_height", sa.Integer(), nullable=True),
        sa.Column("primary_codec", sa.Text(), nullable=True),
        sa.Column("is_h265", sa.Integer(), server_default="0", nullable=False),
        sa.Column("primary_bitrate", sa.Integer(), nullable=True),
        sa.Column("primary_fps", sa.Float(), nullable=True),
        sa.Column("total_size_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("digg_count", sa.Integer(), nullable=True),
        sa.Column("comment_count", sa.Integer(), nullable=True),
        sa.Column("collect_count", sa.Integer(), nullable=True),
        sa.Column("share_count", sa.Integer(), nullable=True),
        sa.Column("published_at", sa.Text(), nullable=True),
        sa.Column("published_at_unix", sa.Integer(), nullable=True),
        sa.Column("share_url", sa.Text(), nullable=True),
        sa.Column("storage_rel_dir", sa.Text(), nullable=False),
        sa.Column("has_raw_initial", sa.Integer(), server_default="0", nullable=False),
        sa.Column("has_raw_latest", sa.Integer(), server_default="0", nullable=False),
        sa.Column("raw_latest_sha256", sa.Text(), nullable=True),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("disappeared_at", sa.Text(), nullable=True),
        sa.Column("upstream_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "archive_status IN ('pending', 'downloading', 'archived', 'partial', 'metadata_only', 'failed')",
            name="ck_archive_status",
        ),
        sa.CheckConstraint(
            "availability IN ('active', 'missing_from_source', 'deleted_upstream', 'private_upstream', 'story_25_filtered', 'restricted_upstream', 'unknown')",
            name="ck_availability",
        ),
        sa.CheckConstraint(
            "work_type IN ('video', 'image_album', 'live_album', 'unknown')", name="ck_work_type"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("platform", "aweme_id"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("works", schema=None) as batch_op:
        batch_op.create_index("idx_works_author_sec_uid", ["author_sec_uid"], unique=False)

    op.create_table(
        "media_assets",
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("rel_path", sa.Text(), nullable=True),
        sa.Column("mime_type", sa.Text(), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("video_codec", sa.Text(), nullable=True),
        sa.Column("audio_codec", sa.Text(), nullable=True),
        sa.Column("bitrate", sa.Integer(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("gear_name", sa.Text(), nullable=True),
        sa.Column("is_h265", sa.Integer(), server_default="0", nullable=False),
        sa.Column("candidate_urls_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("required_headers_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("probe_json", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "(role IN ('image_slide', 'live_photo_video') AND sort_order >= 1) OR (role NOT IN ('image_slide', 'live_photo_video') AND sort_order = 0)",
            name="ck_media_assets_sort_order",
        ),
        sa.CheckConstraint(
            "role IN ('video_primary', 'image_slide', 'live_photo_video', 'audio_bgm', 'cover_origin', 'cover_thumb', 'author_avatar')",
            name="ck_role",
        ),
        sa.CheckConstraint(
            "status != 'ready' OR rel_path IS NOT NULL", name="ck_media_assets_ready"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'downloading', 'ready', 'failed', 'unavailable')",
            name="ck_status",
        ),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("work_id", "role", "sort_order"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("media_assets", schema=None) as batch_op:
        batch_op.create_index("idx_media_assets_status", ["status", "work_id"], unique=False)

    op.create_table(
        "sync_cursors",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("scope_key", sa.Text(), nullable=False),
        sa.Column("backfill_cursor", sa.Text(), nullable=True),
        sa.Column("backfill_completed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_incremental_at", sa.Text(), nullable=True),
        sa.Column("last_deep_sync_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "scope_key"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "sync_jobs",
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
        sa.CheckConstraint(
            "scope IN ('all', 'like', 'bookmark', 'collections', 'single_collection', 'manual_url', 'retry_downloads')",
            name="ck_scope",
        ),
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
    with op.batch_alter_table("sync_jobs", schema=None) as batch_op:
        batch_op.create_index("idx_sync_jobs_status", ["status"], unique=False)
        batch_op.create_index(
            "uq_sync_jobs_active_list_account",
            ["account_id"],
            unique=True,
            sqlite_where=sa.text(
                "status IN ('queued', 'running') AND scope IN ('all', 'like', 'bookmark', 'collections', 'single_collection')"
            ),
        )

    op.create_table(
        "work_snapshots",
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("availability", sa.Text(), nullable=False),
        sa.Column("desc_text", sa.Text(), nullable=True),
        sa.Column("author_nickname", sa.Text(), nullable=True),
        sa.Column("stats_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("raw_sha256", sa.Text(), nullable=True),
        sa.Column("captured_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "availability IN ('active', 'missing_from_source', 'deleted_upstream', 'private_upstream', 'story_25_filtered', 'restricted_upstream', 'unknown')",
            name="ck_availability",
        ),
        sa.CheckConstraint(
            "reason IN ('initial', 'metadata_changed', 'availability_changed', 'tombstone')",
            name="ck_reason",
        ),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "collections",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("remote_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("reported_item_count", sa.Integer(), nullable=True),
        sa.Column("cover_rel_path", sa.Text(), nullable=True),
        sa.Column("raw_meta_json", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="present", nullable=False),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_job_id", sa.Integer(), nullable=True),
        sa.Column("removed_at", sa.Text(), nullable=True),
        sa.CheckConstraint("state IN ('present', 'removed_from_source')", name="ck_state"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "remote_id"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "download_tasks",
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("bytes_downloaded", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bytes_total", sa.Integer(), nullable=True),
        sa.Column("next_retry_at", sa.Text(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'url_expired', 'canceled')",
            name="ck_status",
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["media_assets.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("download_tasks", schema=None) as batch_op:
        batch_op.create_index(
            "idx_download_tasks_queue", ["status", "next_retry_at", "id"], unique=False
        )
        batch_op.create_index(
            "uq_download_tasks_active_asset",
            ["asset_id"],
            unique=True,
            sqlite_where=sa.text("status IN ('queued', 'running')"),
        )

    op.create_table(
        "system_events",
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
            "category IN ('auth', 'verification', 'sync', 'download', 'availability', 'system')",
            name="ck_category",
        ),
        sa.CheckConstraint("level IN ('info', 'warning', 'error')", name="ck_level"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "work_relations",
        sa.Column("account_id", sa.Integer(), nullable=False),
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
        sa.CheckConstraint(
            "source_type IN ('like', 'bookmark', 'manual_url')", name="ck_source_type"
        ),
        sa.CheckConstraint("state IN ('present', 'removed_from_source')", name="ck_state"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "work_id", "source_type"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "collection_items",
        sa.Column("collection_id", sa.Integer(), nullable=False),
        sa.Column("work_id", sa.Integer(), nullable=False),
        sa.Column("sort_position", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="present", nullable=False),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_job_id", sa.Integer(), nullable=True),
        sa.Column("removed_at", sa.Text(), nullable=True),
        sa.CheckConstraint("state IN ('present', 'removed_from_source')", name="ck_state"),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["work_id"], ["works.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("collection_id", "work_id"),
        sqlite_autoincrement=True,
    )

    op.create_index(
        "idx_works_published_at", "works", [sa.text("published_at DESC"), sa.text("id DESC")]
    )
    op.create_index(
        "idx_works_first_seen_at", "works", [sa.text("first_seen_at DESC"), sa.text("id DESC")]
    )
    op.create_index(
        "idx_works_availability", "works", ["availability", sa.text("first_seen_at DESC")]
    )
    op.create_index(
        "idx_works_archive_status", "works", ["archive_status", sa.text("updated_at DESC")]
    )
    op.create_index("idx_works_work_type", "works", ["work_type", sa.text("first_seen_at DESC")])
    op.create_index(
        "idx_works_disappeared_at", "works", [sa.text("disappeared_at DESC"), sa.text("id DESC")]
    )
    op.create_index(
        "idx_works_total_size_bytes",
        "works",
        [sa.text("total_size_bytes DESC"), sa.text("id DESC")],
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
    op.create_index(
        "idx_collection_items_list",
        "collection_items",
        ["collection_id", "state", sa.text("sort_position ASC"), sa.text("first_seen_at DESC")],
    )
    op.create_index(
        "idx_work_snapshots_work_captured",
        "work_snapshots",
        ["work_id", sa.text("captured_at DESC")],
    )
    op.create_index(
        "idx_sync_jobs_account_created", "sync_jobs", ["account_id", sa.text("created_at DESC")]
    )
    event_order = [sa.text("created_at DESC"), sa.text("id DESC")]
    op.create_index("idx_system_events_created", "system_events", event_order)
    op.create_index(
        "idx_system_events_unacknowledged",
        "system_events",
        event_order,
        sqlite_where=sa.text("acknowledged_at IS NULL AND level IN ('warning', 'error')"),
    )

    columns = ("desc_text", "author_nickname", "author_unique_id", "hashtags_text", "music_title")
    names = ", ".join(columns)
    old_values = ", ".join(f"old.{name}" for name in columns)
    new_values = ", ".join(f"new.{name}" for name in columns)
    op.execute(
        f"CREATE VIRTUAL TABLE works_fts USING fts5({names}, "
        "content='works', content_rowid='id', tokenize='trigram case_sensitive 0')"
    )
    insert = f"INSERT INTO works_fts(rowid, {names}) VALUES (new.id, {new_values});"
    delete = (
        f"INSERT INTO works_fts(works_fts, rowid, {names}) VALUES ('delete', old.id, {old_values});"
    )
    op.execute(f"CREATE TRIGGER works_fts_ai AFTER INSERT ON works BEGIN {insert} END")
    op.execute(
        f"CREATE TRIGGER works_fts_au AFTER UPDATE OF {names} ON works BEGIN {delete} {insert} END"
    )
    op.execute(f"CREATE TRIGGER works_fts_ad AFTER DELETE ON works BEGIN {delete} END")


def downgrade() -> None:
    for trigger in ("works_fts_ai", "works_fts_au", "works_fts_ad"):
        op.execute(f"DROP TRIGGER {trigger}")
    op.execute("DROP TABLE works_fts")
    op.drop_table("collection_items")
    op.drop_table("work_relations")
    op.drop_table("system_events")
    op.drop_table("download_tasks")
    op.drop_table("collections")
    op.drop_table("work_snapshots")
    op.drop_table("sync_jobs")
    op.drop_table("sync_cursors")
    op.drop_table("media_assets")
    op.drop_table("works")
    op.drop_table("change_log")
    op.drop_table("auth_sessions")
    op.drop_table("app_settings")
    op.drop_table("api_keys")
    op.drop_table("accounts")

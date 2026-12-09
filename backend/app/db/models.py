"""SQLite mappings. Timestamps use fixed-width UTC text so indexes sort chronologically."""

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

WORK_TYPES = ("video", "image_album", "live_album", "unknown")
AVAILABILITIES = (
    "active",
    "missing_from_source",
    "deleted_upstream",
    "private_upstream",
    "story_25_filtered",
    "restricted_upstream",
    "unknown",
)
ARCHIVE_STATUSES = ("pending", "downloading", "archived", "partial", "metadata_only", "failed")
SOURCE_TYPES = ("like", "bookmark", "manual_url")
RELATION_STATES = ("present", "removed_from_source")
ASSET_ROLES = (
    "video_primary",
    "image_slide",
    "live_photo_video",
    "audio_bgm",
    "cover_origin",
    "cover_thumb",
    "author_avatar",
)
ASSET_STATUSES = ("pending", "downloading", "ready", "failed", "unavailable")
LIST_SCOPES = ("all", "like", "bookmark", "collections", "single_collection")
ACTIVE_JOBS_SQL = "status IN ('queued', 'running')"
ACTIVE_LIST_JOBS_SQL = f"{ACTIVE_JOBS_SQL} AND scope IN {LIST_SCOPES!r}"


def format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def utc_now() -> str:
    return format_utc(datetime.now(UTC))


class Base(DeclarativeBase):
    type_annotation_map = {str: Text}


class RowId:
    id: Mapped[int] = mapped_column(primary_key=True)


def choices(column: str, values: tuple[str, ...]) -> CheckConstraint:
    return CheckConstraint(f"{column} IN {values!r}", name=f"ck_{column}")


class Account(RowId, Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index(
            "uq_accounts_platform_sec_uid",
            "platform",
            "sec_uid",
            unique=True,
            sqlite_where=text("sec_uid IS NOT NULL"),
        ),
        choices(
            "auth_status",
            (
                "active",
                "unconfigured",
                "session_expired",
                "verification_required",
                "paused_manual",
                "error",
            ),
        ),
        {"sqlite_autoincrement": True},
    )

    platform: Mapped[str] = mapped_column(server_default="douyin")
    label: Mapped[str]
    sec_uid: Mapped[str | None]
    uid: Mapped[str | None]
    nickname: Mapped[str | None]
    adapter_name: Mapped[str] = mapped_column(server_default="f2")
    credentials_enc: Mapped[str | None]
    credentials_meta_json: Mapped[str] = mapped_column(server_default="{}")
    credentials_updated_at: Mapped[str | None]
    auth_status: Mapped[str] = mapped_column(server_default="unconfigured")
    auth_status_reason: Mapped[str | None]
    last_health_check_at: Mapped[str | None]
    cooldown_until: Mapped[str | None]
    sync_enabled: Mapped[int] = mapped_column(server_default="1")
    sync_scopes_json: Mapped[str] = mapped_column(
        server_default='["like","bookmark","collections"]'
    )
    poll_interval_minutes: Mapped[int] = mapped_column(server_default="120")
    deep_sync_interval_days: Mapped[int] = mapped_column(server_default="7")
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class Work(RowId, Base):
    __tablename__ = "works"
    __table_args__ = (
        UniqueConstraint("platform", "aweme_id"),
        Index("idx_works_published_at", text("published_at DESC"), text("id DESC")),
        Index("idx_works_first_seen_at", text("first_seen_at DESC"), text("id DESC")),
        Index("idx_works_availability", "availability", text("first_seen_at DESC")),
        Index("idx_works_archive_status", "archive_status", text("updated_at DESC")),
        Index("idx_works_work_type", "work_type", text("first_seen_at DESC")),
        Index("idx_works_author_sec_uid", "author_sec_uid"),
        Index("idx_works_disappeared_at", text("disappeared_at DESC"), text("id DESC")),
        Index("idx_works_total_size_bytes", text("total_size_bytes DESC"), text("id DESC")),
        choices("work_type", WORK_TYPES),
        choices("availability", AVAILABILITIES),
        choices("archive_status", ARCHIVE_STATUSES),
        {"sqlite_autoincrement": True},
    )

    platform: Mapped[str] = mapped_column(server_default="douyin")
    aweme_id: Mapped[str]
    work_type: Mapped[str] = mapped_column(server_default="unknown")
    availability: Mapped[str] = mapped_column(server_default="active")
    archive_status: Mapped[str] = mapped_column(server_default="pending")
    is_stub: Mapped[int] = mapped_column(server_default="0")
    desc_text: Mapped[str] = mapped_column(server_default="")
    hashtags_json: Mapped[str] = mapped_column(server_default="[]")
    hashtags_text: Mapped[str] = mapped_column(server_default="")
    author_sec_uid: Mapped[str | None]
    author_uid: Mapped[str | None]
    author_unique_id: Mapped[str | None]
    author_nickname: Mapped[str] = mapped_column(server_default="")
    author_signature: Mapped[str | None]
    music_id: Mapped[str | None]
    music_title: Mapped[str | None]
    music_author: Mapped[str | None]
    ip_label: Mapped[str | None]
    duration_ms: Mapped[int | None]
    image_count: Mapped[int] = mapped_column(server_default="0")
    live_photo_count: Mapped[int] = mapped_column(server_default="0")
    primary_width: Mapped[int | None]
    primary_height: Mapped[int | None]
    primary_codec: Mapped[str | None]
    is_h265: Mapped[int] = mapped_column(server_default="0")
    primary_bitrate: Mapped[int | None]
    primary_fps: Mapped[float | None]
    total_size_bytes: Mapped[int] = mapped_column(server_default="0")
    digg_count: Mapped[int | None]
    comment_count: Mapped[int | None]
    collect_count: Mapped[int | None]
    share_count: Mapped[int | None]
    published_at: Mapped[str | None]
    published_at_unix: Mapped[int | None]
    share_url: Mapped[str | None]
    storage_rel_dir: Mapped[str]
    has_raw_initial: Mapped[int] = mapped_column(server_default="0")
    has_raw_latest: Mapped[int] = mapped_column(server_default="0")
    raw_latest_sha256: Mapped[str | None]
    first_seen_at: Mapped[str] = mapped_column(default=utc_now)
    last_seen_at: Mapped[str] = mapped_column(default=utc_now)
    archived_at: Mapped[str | None]
    disappeared_at: Mapped[str | None]
    upstream_reason: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class SourceObservation:
    state: Mapped[str] = mapped_column(server_default="present")
    first_seen_at: Mapped[str] = mapped_column(default=utc_now)
    last_seen_at: Mapped[str] = mapped_column(default=utc_now)
    last_seen_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("sync_jobs.id", ondelete="SET NULL")
    )
    removed_at: Mapped[str | None]


class WorkRelation(RowId, SourceObservation, Base):
    __tablename__ = "work_relations"
    __table_args__ = (
        UniqueConstraint("account_id", "work_id", "source_type"),
        Index(
            "idx_work_relations_feed",
            "account_id",
            "source_type",
            "state",
            text("first_seen_at DESC"),
            text("work_id DESC"),
        ),
        Index(
            "idx_work_relations_order",
            "account_id",
            "source_type",
            "state",
            text("sort_position ASC"),
            text("work_id DESC"),
        ),
        choices("source_type", SOURCE_TYPES),
        choices("state", RELATION_STATES),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    source_type: Mapped[str]
    sort_position: Mapped[int | None]
    source_input_url: Mapped[str | None]


class Collection(RowId, SourceObservation, Base):
    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("account_id", "remote_id"),
        choices("state", RELATION_STATES),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    remote_id: Mapped[str]
    name: Mapped[str]
    description: Mapped[str | None]
    reported_item_count: Mapped[int | None]
    cover_rel_path: Mapped[str | None]
    raw_meta_json: Mapped[str | None]
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class CollectionItem(RowId, SourceObservation, Base):
    __tablename__ = "collection_items"
    __table_args__ = (
        UniqueConstraint("collection_id", "work_id"),
        Index(
            "idx_collection_items_list",
            "collection_id",
            "state",
            text("sort_position ASC"),
            text("first_seen_at DESC"),
        ),
        choices("state", RELATION_STATES),
        {"sqlite_autoincrement": True},
    )

    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    sort_position: Mapped[int | None]


class MediaAsset(RowId, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        UniqueConstraint("work_id", "role", "sort_order"),
        Index("idx_media_assets_status", "status", "work_id"),
        choices("role", ASSET_ROLES),
        choices("status", ASSET_STATUSES),
        CheckConstraint(
            "(role IN ('image_slide', 'live_photo_video') AND sort_order >= 1) OR "
            "(role NOT IN ('image_slide', 'live_photo_video') AND sort_order = 0)",
            name="ck_media_assets_sort_order",
        ),
        CheckConstraint("status != 'ready' OR rel_path IS NOT NULL", name="ck_media_assets_ready"),
        {"sqlite_autoincrement": True},
    )

    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    role: Mapped[str]
    sort_order: Mapped[int] = mapped_column(server_default="0")
    status: Mapped[str] = mapped_column(server_default="pending")
    rel_path: Mapped[str | None]
    mime_type: Mapped[str | None]
    file_size_bytes: Mapped[int | None]
    sha256: Mapped[str | None]
    width: Mapped[int | None]
    height: Mapped[int | None]
    duration_ms: Mapped[int | None]
    video_codec: Mapped[str | None]
    audio_codec: Mapped[str | None]
    bitrate: Mapped[int | None]
    fps: Mapped[float | None]
    gear_name: Mapped[str | None]
    is_h265: Mapped[int] = mapped_column(server_default="0")
    candidate_urls_json: Mapped[str] = mapped_column(server_default="[]")
    required_headers_json: Mapped[str] = mapped_column(server_default="{}")
    probe_json: Mapped[str | None]
    last_error: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class WorkSnapshot(RowId, Base):
    __tablename__ = "work_snapshots"
    __table_args__ = (
        Index("idx_work_snapshots_work_captured", "work_id", text("captured_at DESC")),
        choices("reason", ("initial", "metadata_changed", "availability_changed", "tombstone")),
        choices("availability", AVAILABILITIES),
        {"sqlite_autoincrement": True},
    )

    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    reason: Mapped[str]
    availability: Mapped[str]
    desc_text: Mapped[str | None]
    author_nickname: Mapped[str | None]
    stats_json: Mapped[str] = mapped_column(server_default="{}")
    raw_sha256: Mapped[str | None]
    captured_at: Mapped[str] = mapped_column(default=utc_now)


class SyncCursor(RowId, Base):
    __tablename__ = "sync_cursors"
    __table_args__ = (UniqueConstraint("account_id", "scope_key"), {"sqlite_autoincrement": True})

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    scope_key: Mapped[str]
    backfill_cursor: Mapped[str | None]
    backfill_completed: Mapped[int] = mapped_column(server_default="0")
    last_incremental_at: Mapped[str | None]
    last_deep_sync_at: Mapped[str | None]
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class SyncJob(RowId, Base):
    __tablename__ = "sync_jobs"
    __table_args__ = (
        Index("idx_sync_jobs_account_created", "account_id", text("created_at DESC")),
        Index("idx_sync_jobs_status", "status"),
        Index(
            "uq_sync_jobs_active_list_account",
            "account_id",
            unique=True,
            sqlite_where=text(ACTIVE_LIST_JOBS_SQL),
        ),
        choices("scope", (*LIST_SCOPES, "manual_url", "retry_downloads")),
        choices("mode", ("incremental", "deep", "single")),
        choices("trigger", ("scheduled", "manual", "startup_recovery")),
        choices(
            "status",
            (
                "queued",
                "running",
                "paused_auth",
                "paused_verification",
                "succeeded",
                "partial_succeeded",
                "failed",
                "canceled",
            ),
        ),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    scope: Mapped[str]
    target_ref: Mapped[str | None]
    mode: Mapped[str]
    trigger: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="queued")
    pages_fetched: Mapped[int] = mapped_column(server_default="0")
    works_seen: Mapped[int] = mapped_column(server_default="0")
    works_created: Mapped[int] = mapped_column(server_default="0")
    works_updated: Mapped[int] = mapped_column(server_default="0")
    works_disappeared: Mapped[int] = mapped_column(server_default="0")
    assets_downloaded: Mapped[int] = mapped_column(server_default="0")
    assets_failed: Mapped[int] = mapped_column(server_default="0")
    current_stage: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    started_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)


class DownloadTask(RowId, Base):
    __tablename__ = "download_tasks"
    __table_args__ = (
        Index("idx_download_tasks_queue", "status", "next_retry_at", "id"),
        Index(
            "uq_download_tasks_active_asset",
            "asset_id",
            unique=True,
            sqlite_where=text(ACTIVE_JOBS_SQL),
        ),
        choices("status", ("queued", "running", "succeeded", "failed", "url_expired", "canceled")),
        {"sqlite_autoincrement": True},
    )

    job_id: Mapped[int | None] = mapped_column(ForeignKey("sync_jobs.id", ondelete="SET NULL"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    asset_id: Mapped[int] = mapped_column(ForeignKey("media_assets.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(server_default="queued")
    attempt_count: Mapped[int] = mapped_column(server_default="0")
    max_attempts: Mapped[int] = mapped_column(server_default="3")
    bytes_downloaded: Mapped[int] = mapped_column(server_default="0")
    bytes_total: Mapped[int | None]
    next_retry_at: Mapped[str | None]
    last_error: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    started_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class SystemEvent(RowId, Base):
    __tablename__ = "system_events"
    __table_args__ = (
        Index("idx_system_events_created", text("created_at DESC"), text("id DESC")),
        Index(
            "idx_system_events_unacknowledged",
            text("created_at DESC"),
            text("id DESC"),
            sqlite_where=text("acknowledged_at IS NULL AND level IN ('warning', 'error')"),
        ),
        choices("level", ("info", "warning", "error")),
        choices("category", ("auth", "verification", "sync", "download", "availability", "system")),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("sync_jobs.id", ondelete="SET NULL"))
    work_id: Mapped[int | None] = mapped_column(ForeignKey("works.id", ondelete="SET NULL"))
    level: Mapped[str]
    category: Mapped[str]
    code: Mapped[str]
    message: Mapped[str]
    detail_json: Mapped[str | None]
    acknowledged_at: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value_json: Mapped[str]
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class AuthSession(RowId, Base):
    __tablename__ = "auth_sessions"
    __table_args__ = {"sqlite_autoincrement": True}

    token_hash_sha256: Mapped[str] = mapped_column(unique=True)
    password_fingerprint: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    expires_at: Mapped[str]
    last_seen_at: Mapped[str] = mapped_column(default=utc_now)
    revoked_at: Mapped[str | None]


class ApiKey(RowId, Base):
    __tablename__ = "api_keys"
    __table_args__ = {"sqlite_autoincrement": True}

    name: Mapped[str]
    key_prefix: Mapped[str]
    key_hash_sha256: Mapped[str] = mapped_column(unique=True)
    last_used_at: Mapped[str | None]
    revoked_at: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)


class ChangeLog(Base):
    __tablename__ = "change_log"
    __table_args__ = (
        Index("idx_change_log_entity", "entity_type", "entity_id"),
        choices("entity_type", ("work", "work_relation", "collection", "collection_item")),
        choices("op", ("upsert", "state_changed", "deleted")),
        {"sqlite_autoincrement": True},
    )

    seq: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str]
    entity_id: Mapped[int]
    op: Mapped[str]
    changed_at: Mapped[str] = mapped_column(default=utc_now)

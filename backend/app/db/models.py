"""SQLite mappings. Timestamps use fixed-width UTC text so indexes sort chronologically."""

from datetime import UTC, datetime

from sqlalchemy import (
    REAL,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    column,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ACCOUNT_AUTH_STATUSES = (
    "active", "unconfigured", "session_expired", "verification_required", "paused_manual", "error",
)
DOWNLOAD_STATUSES = ("queued", "running", "succeeded", "failed", "url_expired", "canceled")
EVENT_LEVELS = ("info", "warning", "error")
EVENT_CATEGORIES = ("auth", "verification", "sync", "download", "availability", "system", "import")
NOTIFICATION_CHANNEL_TYPES = ("webhook", "bark", "telegram", "feishu", "wecom")
NOTIFICATION_LAST_STATUSES = ("succeeded", "failed")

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
SOURCE_TYPES = ("like", "bookmark", "manual_url", "local_import")
RELATION_STATES = ("present", "removed_from_source")
INTERACTION_SYNC_STATUSES = (
    "synced",
    "local_only",
    "pending_sync",
    "sync_failed",
    "upstream_unavailable",
)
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
CREATOR_ORIGINS = ("manual_url", "following", "local_import")
CREATOR_STATES = ("active", "unsubscribed", "merged")
CREATOR_UPSTREAM_STATUSES = ("unknown", "normal", "private", "banned", "not_found")
LIST_SCOPES = (
    "all", "like", "bookmark", "collections", "single_collection", "creators", "single_creator",
)
ACTIVE_JOBS_SQL = "status IN ('queued', 'running')"
ACTIVE_AUTO_RETRY_SQL = f"{ACTIVE_JOBS_SQL} AND scope = 'retry_downloads' AND trigger = 'scheduled'"
RETRY_DUE_SQL = "status IN ('failed', 'url_expired') AND next_retry_at IS NOT NULL"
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
        choices("auth_status", ACCOUNT_AUTH_STATUSES),
        Index("idx_accounts_archived_at", "archived_at", "id"),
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
    archived_at: Mapped[str | None]
    cooldown_until: Mapped[str | None]
    sync_enabled: Mapped[int] = mapped_column(server_default="1")
    sync_scopes_json: Mapped[str] = mapped_column(
        server_default='["like","bookmark","collections"]'
    )
    poll_interval_minutes: Mapped[int] = mapped_column(server_default="120")
    deep_sync_interval_days: Mapped[int] = mapped_column(server_default="7")
    quiet_hours_enabled: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint("quiet_hours_enabled IN (0, 1)", name="ck_accounts_quiet_hours_enabled"),
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    quiet_hours_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="[]",
        server_default="[]",
    )
    quiet_hours_tz_offset_minutes: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint(
            "quiet_hours_tz_offset_minutes BETWEEN -720 AND 840",
            name="ck_accounts_quiet_hours_tz_offset",
        ),
        nullable=False,
        default=480,
        server_default=text("480"),
    )
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class Work(RowId, Base):
    __tablename__ = "works"
    __table_args__ = (
        UniqueConstraint("platform", "aweme_id"),
        Index("idx_works_published_at", column("published_at").desc(), column("id").desc()),
        Index("idx_works_first_seen_at", column("first_seen_at").desc(), column("id").desc()),
        Index("idx_works_availability", "availability", column("first_seen_at").desc()),
        Index("idx_works_archive_status", "archive_status", column("updated_at").desc()),
        Index("idx_works_work_type", "work_type", column("first_seen_at").desc()),
        Index("idx_works_author_sec_uid", "author_sec_uid"),
        Index("idx_works_disappeared_at", column("disappeared_at").desc(), column("id").desc()),
        Index("idx_works_total_size_bytes", column("total_size_bytes").desc(), column("id").desc()),
        choices("work_type", WORK_TYPES),
        CheckConstraint("has_import_source IN (0, 1)", name="ck_works_has_import_source"),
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
    has_import_source: Mapped[int] = mapped_column(server_default="0")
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
        Index(
            "uq_work_relations_account_source", "account_id", "work_id", "source_type",
            unique=True, sqlite_where=text("account_id IS NOT NULL"),
        ),
        Index(
            "uq_work_relations_global_source", "work_id", "source_type",
            unique=True, sqlite_where=text("account_id IS NULL"),
        ),
        Index(
            "idx_work_relations_local_feed", "source_type", "state",
            column("first_seen_at").desc(), column("work_id").desc(),
            sqlite_where=text("account_id IS NULL"),
        ),
        CheckConstraint(
            "(source_type = 'local_import' AND account_id IS NULL) OR "
            "(source_type != 'local_import' AND account_id IS NOT NULL)",
            name="ck_work_relations_account_scope",
        ),
        Index(
            "idx_work_relations_feed",
            "account_id",
            "source_type",
            "state",
            column("first_seen_at").desc(),
            column("work_id").desc(),
        ),
        Index(
            "idx_work_relations_order",
            "account_id",
            "source_type",
            "state",
            column("sort_position").asc(),
            column("work_id").desc(),
        ),
        Index("idx_work_relations_work", "work_id", "account_id", "source_type", "state"),
        choices("source_type", SOURCE_TYPES),
        choices("state", RELATION_STATES),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    source_type: Mapped[str]
    sort_position: Mapped[int | None]
    source_input_url: Mapped[str | None]


class WorkInteraction(RowId, Base):
    __tablename__ = "work_interactions"
    __table_args__ = (
        Index(
            "uq_work_interactions_account_work",
            "account_id",
            "work_id",
            unique=True,
            sqlite_where=text("account_id IS NOT NULL"),
        ),
        Index(
            "uq_work_interactions_global_work",
            "work_id",
            unique=True,
            sqlite_where=text("account_id IS NULL"),
        ),
        Index("idx_work_interactions_work", "work_id", "account_id"),
        Index(
            "idx_work_interactions_account_liked",
            "account_id",
            "liked",
            "work_id",
            sqlite_where=text("liked = 1"),
        ),
        Index(
            "idx_work_interactions_account_bookmarked",
            "account_id",
            "bookmarked",
            "work_id",
            sqlite_where=text("bookmarked = 1"),
        ),
        CheckConstraint("liked IN (0, 1)", name="ck_work_interactions_liked"),
        CheckConstraint("bookmarked IN (0, 1)", name="ck_work_interactions_bookmarked"),
        CheckConstraint(
            f"liked_sync_status IN {INTERACTION_SYNC_STATUSES!r}",
            name="ck_work_interactions_liked_sync_status",
        ),
        CheckConstraint(
            f"bookmarked_sync_status IN {INTERACTION_SYNC_STATUSES!r}",
            name="ck_work_interactions_bookmarked_sync_status",
        ),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    liked: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    bookmarked: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    liked_updated_at: Mapped[str | None]
    bookmarked_updated_at: Mapped[str | None]
    liked_sync_status: Mapped[str] = mapped_column(server_default="local_only")
    bookmarked_sync_status: Mapped[str] = mapped_column(server_default="local_only")
    liked_synced_at: Mapped[str | None]
    bookmarked_synced_at: Mapped[str | None]
    last_sync_error: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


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
            column("sort_position").asc(),
            column("first_seen_at").desc(),
        ),
        Index("idx_collection_items_work", "work_id", "collection_id", "state"),
        choices("state", RELATION_STATES),
        {"sqlite_autoincrement": True},
    )

    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    sort_position: Mapped[int | None]


class Creator(RowId, Base):
    __tablename__ = "creators"
    __table_args__ = (
        choices("origin", CREATOR_ORIGINS),
        choices("state", CREATOR_STATES),
        choices("upstream_status", CREATOR_UPSTREAM_STATUSES),
        CheckConstraint(
            "length(trim(nickname)) > 0 AND length(trim(normalized_nickname)) > 0",
            name="ck_creators_nickname_nonempty",
        ),
        CheckConstraint("sync_enabled IN (0, 1)", name="ck_creators_sync_enabled"),
        CheckConstraint("is_private IN (0, 1)", name="ck_creators_is_private"),
        CheckConstraint("sec_uid IS NOT NULL OR sync_enabled = 0",
                        name="ck_creators_local_sync_disabled"),
        CheckConstraint(
            "(state = 'unsubscribed' AND unsubscribed_at IS NOT NULL AND sync_enabled = 0) OR "
            "(state != 'unsubscribed' AND unsubscribed_at IS NULL)",
            name="ck_creators_unsubscribed",
        ),
        CheckConstraint(
            "(state = 'merged' AND merged_into_creator_id IS NOT NULL AND merged_at IS NOT NULL "
            "AND sec_uid IS NULL AND sync_enabled = 0) OR "
            "(state != 'merged' AND merged_into_creator_id IS NULL AND merged_at IS NULL)",
            name="ck_creators_merged",
        ),
        CheckConstraint("merged_into_creator_id IS NULL OR merged_into_creator_id != id",
                        name="ck_creators_no_self_merge"),
        CheckConstraint(
            "(reported_aweme_count IS NULL OR reported_aweme_count >= 0) AND "
            "(follower_count IS NULL OR follower_count >= 0)",
            name="ck_creators_counts_nonneg",
        ),
        Index("uq_creators_account_sec_uid", "account_id", "platform", "sec_uid", unique=True,
              sqlite_where=text("sec_uid IS NOT NULL")),
        Index("uq_creators_account_local_nickname", "account_id", "platform", "normalized_nickname",
              unique=True, sqlite_where=text("sec_uid IS NULL AND state != 'merged'")),
        Index("idx_creators_account_state", "account_id", "state", "sync_enabled", "id"),
        Index("idx_creators_account_norm_nick", "account_id", "normalized_nickname"),
        Index("idx_creators_merged_into", "merged_into_creator_id",
              sqlite_where=text("merged_into_creator_id IS NOT NULL")),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    platform: Mapped[str] = mapped_column(server_default="douyin")
    sec_uid: Mapped[str | None]
    uid: Mapped[str | None]
    unique_id: Mapped[str | None]
    nickname: Mapped[str]
    normalized_nickname: Mapped[str]
    signature: Mapped[str | None]
    origin: Mapped[str]
    state: Mapped[str] = mapped_column(server_default="active")
    upstream_status: Mapped[str] = mapped_column(server_default="unknown")
    sync_enabled: Mapped[int] = mapped_column(server_default="0")
    is_private: Mapped[int] = mapped_column(server_default="0")
    reported_aweme_count: Mapped[int | None]
    follower_count: Mapped[int | None]
    raw_meta_json: Mapped[str | None]
    note: Mapped[str | None]
    profile_synced_at: Mapped[str | None]
    unsubscribed_at: Mapped[str | None]
    merged_into_creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("creators.id", ondelete="RESTRICT")
    )
    merged_at: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class CreatorWork(RowId, SourceObservation, Base):
    __tablename__ = "creator_works"
    __table_args__ = (
        UniqueConstraint("creator_id", "work_id"),
        choices("state", RELATION_STATES),
        CheckConstraint("has_remote_source IN (0, 1)", name="ck_creator_works_remote"),
        CheckConstraint("has_local_source IN (0, 1)", name="ck_creator_works_local"),
        CheckConstraint("has_remote_source = 1 OR has_local_source = 1",
                        name="ck_creator_works_origin"),
        CheckConstraint("is_pinned IN (0, 1)", name="ck_creator_works_pinned"),
        CheckConstraint(
            "has_remote_source = 1 OR (state = 'present' AND removed_at IS NULL "
            "AND last_seen_job_id IS NULL AND is_pinned = 0 AND sort_position IS NULL)",
            name="ck_creator_works_local_immutable_state",
        ),
        Index("idx_creator_works_list", "creator_id", "state", column("sort_position").asc(),
              column("first_seen_at").desc(), column("work_id").desc()),
        Index("idx_creator_works_work", "work_id", "creator_id", "has_remote_source", "state"),
        Index("idx_creator_works_remote_present", "creator_id", "work_id",
              sqlite_where=text("has_remote_source = 1 AND state = 'present'")),
        {"sqlite_autoincrement": True},
    )

    creator_id: Mapped[int] = mapped_column(ForeignKey("creators.id", ondelete="RESTRICT"))
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="RESTRICT"))
    has_remote_source: Mapped[int] = mapped_column(server_default="0")
    has_local_source: Mapped[int] = mapped_column(server_default="0")
    is_pinned: Mapped[int] = mapped_column(server_default="0")
    sort_position: Mapped[int | None]


class MediaAsset(RowId, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        UniqueConstraint("work_id", "role", "sort_order"),
        Index("idx_media_assets_status", "status", "work_id"),
        Index(
            "idx_media_assets_ready_sha256", "sha256",
            sqlite_where=text("status = 'ready' AND sha256 IS NOT NULL"),
        ),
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
        Index("idx_work_snapshots_work_captured", "work_id", column("captured_at").desc()),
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
        Index("idx_sync_jobs_account_created", "account_id", column("created_at").desc()),
        Index("idx_sync_jobs_status", "status"),
        Index(
            "uq_sync_jobs_active_list_account",
            "account_id",
            unique=True,
            sqlite_where=text(ACTIVE_LIST_JOBS_SQL),
        ),
        Index("idx_sync_jobs_account_id", "account_id", column("id").desc()),
        Index(
            "uq_sync_jobs_active_auto_retry", "account_id", unique=True,
            sqlite_where=text(ACTIVE_AUTO_RETRY_SQL),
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
        Index(
            "idx_download_tasks_account_id", "account_id", column("id").desc(),
            sqlite_where=text("account_id IS NOT NULL"),
        ),
        Index(
            "idx_download_tasks_job_id", "job_id", "status", "id",
            sqlite_where=text("job_id IS NOT NULL"),
        ),
        Index("idx_download_tasks_retry_due", "next_retry_at", "id", sqlite_where=text(RETRY_DUE_SQL)),
        Index(
            "uq_download_tasks_scheduled_asset", "asset_id", unique=True,
            sqlite_where=text("next_retry_at IS NOT NULL"),
        ),
        choices("status", DOWNLOAD_STATUSES),
        {"sqlite_autoincrement": True},
    )

    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    error_code: Mapped[str | None]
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
        Index("idx_system_events_created", column("created_at").desc(), column("id").desc()),
        Index(
            "idx_system_events_unacknowledged",
            column("created_at").desc(),
            column("id").desc(),
            sqlite_where=text("acknowledged_at IS NULL AND level IN ('warning', 'error')"),
        ),
        Index(
            "idx_system_events_account_id", "account_id", column("id").desc(),
            sqlite_where=text("account_id IS NOT NULL"),
        ),
        Index(
            "idx_system_events_account_unack", "account_id", column("id").desc(),
            sqlite_where=text(
                "acknowledged_at IS NULL AND level IN ('warning', 'error') AND account_id IS NOT NULL"
            ),
        ),
        choices("level", EVENT_LEVELS),
        choices("category", EVENT_CATEGORIES),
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


class NotificationChannel(RowId, Base):
    __tablename__ = "notification_channels"
    __table_args__ = (
        choices("channel_type", NOTIFICATION_CHANNEL_TYPES),
        CheckConstraint("enabled IN (0, 1)", name="ck_notification_enabled"),
        CheckConstraint("enabled = 0 OR config_enc IS NOT NULL", name="ck_notification_config"),
        CheckConstraint("cooldown_seconds BETWEEN 0 AND 86400", name="ck_notification_cooldown"),
        CheckConstraint(
            f"last_status IS NULL OR last_status IN {NOTIFICATION_LAST_STATUSES!r}",
            name="ck_notification_status",
        ),
        CheckConstraint("consecutive_failures >= 0", name="ck_notification_failures"),
        Index("idx_notification_channels_enabled", "enabled", "id"),
        Index(
            "idx_notification_channels_account", "account_id",
            sqlite_where=text("account_id IS NOT NULL"),
        ),
        {"sqlite_autoincrement": True},
    )

    name: Mapped[str]
    channel_type: Mapped[str]
    enabled: Mapped[int] = mapped_column(server_default="1")
    config_enc: Mapped[str | None]
    config_meta_json: Mapped[str] = mapped_column(server_default="{}")
    levels_json: Mapped[str] = mapped_column(server_default='["warning","error"]')
    categories_json: Mapped[str] = mapped_column(
        server_default='["auth","verification","sync","download"]'
    )
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    cooldown_seconds: Mapped[int] = mapped_column(server_default="300")
    last_attempt_at: Mapped[str | None]
    last_sent_at: Mapped[str | None]
    last_status: Mapped[str | None]
    last_error_code: Mapped[str | None]
    last_error: Mapped[str | None]
    consecutive_failures: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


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
        choices("entity_type", (
            "work", "work_relation", "collection", "collection_item", "creator", "creator_work",
        )),
        choices("op", ("upsert", "state_changed", "deleted")),
        {"sqlite_autoincrement": True},
    )

    seq: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str]
    entity_id: Mapped[int]
    op: Mapped[str]
    changed_at: Mapped[str] = mapped_column(default=utc_now)


IMPORT_MODES = ("upload", "directory")
IMPORT_BATCH_STATUSES = (
    "uploading", "scanning", "preview_ready", "queued", "running", "succeeded",
    "partial_succeeded", "failed", "canceled", "expired",
)
IMPORT_FORMATS = (
    "dy_vault", "douyin_raw", "ytdlp_info", "flat_json", "nfo_xml",
    "sidecar_txt", "pure_media", "unknown",
)
IMPORT_MATCH_STATUSES = ("new", "merge_missing", "duplicate_skip", "conflict", "error")
IMPORT_COMMIT_STATUSES = ("pending", "running", "imported", "merged", "skipped", "failed", "canceled")


IMPORT_TARGET_MODES = ("library", "creator")
IMPORT_CREATOR_STRATEGIES = ("auto_dir", "single_creator")
IMPORT_CREATOR_SOURCES = (
    "sidecar_sec_uid", "sidecar_nickname", "dir_sec_uid", "dir_name", "unassigned",
)
IMPORT_CREATOR_ACTIONS = ("match_existing", "create_local", "unassigned")


class ImportBatch(RowId, Base):
    __tablename__ = "import_batches"
    __table_args__ = (
        CheckConstraint(f"mode IN {IMPORT_MODES!r}", name="ck_import_batches_mode"),
        CheckConstraint(f"status IN {IMPORT_BATCH_STATUSES!r}", name="ck_import_batches_status"),
        CheckConstraint(
            "(mode = 'directory' AND source_subpath IS NOT NULL AND staging_rel_dir IS NULL) OR "
            "(mode = 'upload' AND source_subpath IS NULL)",
            name="ck_import_batches_mode_path",
        ),
        CheckConstraint("preview_truncated IN (0, 1)", name="ck_import_batches_truncated"),
        CheckConstraint("recursive IN (0, 1)", name="ck_import_batches_recursive"),
        Index("idx_import_batches_status_created", "status", column("created_at").desc()),
        Index("idx_import_batches_expires", "expires_at", sqlite_where=text("expires_at IS NOT NULL")),
        Index("uq_import_batches_active_scan", text("(1)"), unique=True,
              sqlite_where=text("status = 'scanning'")),
        Index("uq_import_batches_active_commit", text("(1)"), unique=True,
              sqlite_where=text(ACTIVE_JOBS_SQL)),
        CheckConstraint(f"target_mode IN {IMPORT_TARGET_MODES!r}",
                        name="ck_import_batches_target_mode"),
        CheckConstraint(
            "(target_mode = 'library' AND target_account_id IS NULL AND creator_strategy IS NULL "
            "AND default_creator_id IS NULL AND default_creator_name IS NULL "
            "AND strip_upload_root IS NULL) OR (target_mode = 'creator' "
            "AND target_account_id IS NOT NULL AND creator_strategy IS NOT NULL "
            f"AND creator_strategy IN {IMPORT_CREATOR_STRATEGIES!r})",
            name="ck_import_batches_creator_strategy",
        ),
        CheckConstraint(
            "coalesce(creator_strategy = 'single_creator', 0) OR "
            "(default_creator_id IS NULL AND default_creator_name IS NULL)",
            name="ck_import_batches_default_creator",
        ),
        CheckConstraint("NOT (default_creator_id IS NOT NULL AND default_creator_name IS NOT NULL)",
                        name="ck_import_batches_default_creator_xor"),
        CheckConstraint("default_creator_name IS NULL OR length(trim(default_creator_name)) > 0",
                        name="ck_import_batches_default_creator_name"),
        CheckConstraint(
            "strip_upload_root IS NULL OR "
            "(mode = 'upload' AND creator_strategy = 'auto_dir' AND strip_upload_root IN (0, 1))",
            name="ck_import_batches_strip_upload_root",
        ),
        Index("idx_import_batches_target_account", "target_account_id", column("id").desc(),
              sqlite_where=text("target_account_id IS NOT NULL")),
        {"sqlite_autoincrement": True},
    )

    target_mode: Mapped[str] = mapped_column(server_default="library")
    target_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT")
    )
    creator_strategy: Mapped[str | None]
    default_creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("creators.id", ondelete="RESTRICT")
    )
    default_creator_name: Mapped[str | None]
    strip_upload_root: Mapped[int | None]
    mode: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="uploading")
    source_subpath: Mapped[str | None]
    recursive: Mapped[int] = mapped_column(server_default="1")
    note: Mapped[str | None]
    staging_rel_dir: Mapped[str | None]
    uploaded_files: Mapped[int] = mapped_column(server_default="0")
    uploaded_bytes: Mapped[int] = mapped_column(server_default="0")
    scanned_entries: Mapped[int] = mapped_column(server_default="0")
    scanned_files: Mapped[int] = mapped_column(server_default="0")
    ignored_files: Mapped[int] = mapped_column(server_default="0")
    preview_truncated: Mapped[int] = mapped_column(server_default="0")
    truncation_reason: Mapped[str | None]
    items_total: Mapped[int] = mapped_column(server_default="0")
    items_new: Mapped[int] = mapped_column(server_default="0")
    items_merge: Mapped[int] = mapped_column(server_default="0")
    items_duplicate: Mapped[int] = mapped_column(server_default="0")
    items_conflict: Mapped[int] = mapped_column(server_default="0")
    items_error: Mapped[int] = mapped_column(server_default="0")
    items_selected: Mapped[int] = mapped_column(server_default="0")
    items_processed: Mapped[int] = mapped_column(server_default="0")
    items_imported: Mapped[int] = mapped_column(server_default="0")
    items_merged: Mapped[int] = mapped_column(server_default="0")
    items_skipped: Mapped[int] = mapped_column(server_default="0")
    items_failed: Mapped[int] = mapped_column(server_default="0")
    bytes_total: Mapped[int] = mapped_column(server_default="0")
    bytes_copied: Mapped[int] = mapped_column(server_default="0")
    current_stage: Mapped[str | None]
    current_label: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    warnings_json: Mapped[str] = mapped_column(server_default="[]")
    expires_at: Mapped[str | None]
    started_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class ImportStagingFile(RowId, Base):
    __tablename__ = "import_staging_files"
    __table_args__ = (
        UniqueConstraint("batch_id", "blob_name"),
        UniqueConstraint("batch_id", "rel_path"),
        CheckConstraint("file_size_bytes >= 0", name="ck_import_staging_files_size"),
        {"sqlite_autoincrement": True},
    )

    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"))
    blob_name: Mapped[str]
    rel_path: Mapped[str]
    file_size_bytes: Mapped[int]
    last_modified_ms: Mapped[int | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)


class ImportItem(RowId, Base):
    __tablename__ = "import_items"
    __table_args__ = (
        choices("detected_format", IMPORT_FORMATS),
        choices("work_type", WORK_TYPES),
        choices("match_status", IMPORT_MATCH_STATUSES),
        choices("commit_status", IMPORT_COMMIT_STATUSES),
        CheckConstraint("is_local_id IN (0, 1)", name="ck_import_items_local_id"),
        CheckConstraint("confidence BETWEEN 0.0 AND 1.0", name="ck_import_items_confidence"),
        CheckConstraint("selected IN (0, 1)", name="ck_import_items_selected"),
        CheckConstraint(
            "selected = 0 OR match_status NOT IN ('conflict', 'error')",
            name="ck_import_items_selectable",
        ),
        Index("idx_import_items_batch_order", "batch_id", "id"),
        Index("idx_import_items_batch_match", "batch_id", "match_status", "id"),
        Index("idx_import_items_batch_commit", "batch_id", "selected", "commit_status", "id"),
        Index("idx_import_items_batch_aweme", "batch_id", "effective_aweme_id",
              sqlite_where=text("effective_aweme_id IS NOT NULL")),
        CheckConstraint(
            f"detected_creator_source IS NULL OR detected_creator_source IN {IMPORT_CREATOR_SOURCES!r}",
            name="ck_import_items_creator_source",
        ),
        CheckConstraint(f"creator_action IS NULL OR creator_action IN {IMPORT_CREATOR_ACTIONS!r}",
                        name="ck_import_items_creator_action"),
        CheckConstraint(
            "CASE creator_action "
            "WHEN 'match_existing' THEN target_creator_id IS NOT NULL "
            "AND target_creator_name IS NULL AND creator_group_key IS NOT NULL "
            "WHEN 'create_local' THEN target_creator_id IS NULL AND target_creator_name IS NOT NULL "
            "AND length(trim(target_creator_name)) > 0 AND creator_group_key IS NOT NULL "
            "WHEN 'unassigned' THEN target_creator_id IS NULL AND target_creator_name IS NULL "
            "AND creator_group_key IS NOT NULL AND creator_group_key = 'unassigned' "
            "ELSE creator_action IS NULL AND target_creator_id IS NULL "
            "AND target_creator_name IS NULL AND creator_group_key IS NULL END",
            name="ck_import_items_creator_target",
        ),
        CheckConstraint("selected = 0 OR creator_action IS NULL OR creator_action != 'unassigned'",
                        name="ck_import_items_creator_selectable"),
        Index("idx_import_items_batch_creator_group", "batch_id", "creator_group_key", "id",
              sqlite_where=text("creator_group_key IS NOT NULL")),
        Index("idx_import_items_target_creator", "target_creator_id",
              sqlite_where=text("target_creator_id IS NOT NULL")),
        {"sqlite_autoincrement": True},
    )

    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"))
    detected_creator_source: Mapped[str | None]
    detected_creator_sec_uid: Mapped[str | None]
    detected_creator_name: Mapped[str | None]
    detected_creator_key: Mapped[str | None]
    creator_group_key: Mapped[str | None]
    creator_action: Mapped[str | None]
    target_creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("creators.id", ondelete="RESTRICT")
    )
    target_creator_name: Mapped[str | None]
    creator_override_json: Mapped[str | None]
    group_key: Mapped[str]
    detected_aweme_id: Mapped[str | None]
    effective_aweme_id: Mapped[str | None]
    id_source: Mapped[str | None]
    is_local_id: Mapped[int] = mapped_column(server_default="0")
    detected_format: Mapped[str]
    confidence: Mapped[float] = mapped_column(REAL, server_default="0.0")
    work_type: Mapped[str] = mapped_column(server_default="unknown")
    match_status: Mapped[str]
    match_reason: Mapped[str | None]
    matched_work_id: Mapped[int | None] = mapped_column(ForeignKey("works.id", ondelete="SET NULL"))
    selected: Mapped[int] = mapped_column(server_default="0")
    commit_status: Mapped[str] = mapped_column(server_default="pending")
    committed_work_id: Mapped[int | None] = mapped_column(ForeignKey("works.id", ondelete="SET NULL"))
    display_title: Mapped[str] = mapped_column(server_default="")
    author_nickname: Mapped[str] = mapped_column(server_default="")
    published_at: Mapped[str | None]
    total_source_bytes: Mapped[int] = mapped_column(server_default="0")
    primary_sha256: Mapped[str | None]
    parsed_metadata_json: Mapped[str] = mapped_column(server_default="{}")
    overrides_json: Mapped[str | None]
    files_json: Mapped[str] = mapped_column(server_default="[]")
    diff_json: Mapped[str] = mapped_column(server_default="{}")
    warnings_json: Mapped[str] = mapped_column(server_default="[]")
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=utc_now)
    updated_at: Mapped[str] = mapped_column(default=utc_now)


class StorageMigration(RowId, Base):
    __tablename__ = "storage_migrations"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('migrate', 'switch_only')",
            name="ck_storage_migrations_mode",
        ),
        CheckConstraint(
            "status IN ('running', 'switching', 'succeeded', 'failed', 'canceled', 'interrupted')",
            name="ck_storage_migrations_status",
        ),
        CheckConstraint(
            "length(source_path) > 0 AND length(target_path) > 0 "
            "AND source_path != target_path",
            name="ck_storage_migrations_paths",
        ),
        CheckConstraint(
            "source_policy IN ('keep_source', 'delete_source')",
            name="ck_storage_migrations_source_policy",
        ),
        CheckConstraint(
            "conflict_policy IN ('abort', 'skip')",
            name="ck_storage_migrations_conflict_policy",
        ),
        CheckConstraint(
            "verify_readback IN (0, 1)",
            name="ck_storage_migrations_verify_readback",
        ),
        CheckConstraint(
            "allow_missing_source_files IN (0, 1)",
            name="ck_storage_migrations_allow_missing_source_files",
        ),
        CheckConstraint(
            "same_filesystem IS NULL OR same_filesystem IN (0, 1)",
            name="ck_storage_migrations_same_filesystem",
        ),
        CheckConstraint(
            "works_total >= 0",
            name="ck_storage_migrations_works_total",
        ),
        CheckConstraint(
            "works_processed >= 0",
            name="ck_storage_migrations_works_processed",
        ),
        CheckConstraint(
            "works_copied >= 0",
            name="ck_storage_migrations_works_copied",
        ),
        CheckConstraint(
            "works_skipped >= 0",
            name="ck_storage_migrations_works_skipped",
        ),
        CheckConstraint(
            "works_failed >= 0",
            name="ck_storage_migrations_works_failed",
        ),
        CheckConstraint(
            "orphan_works_count >= 0",
            name="ck_storage_migrations_orphan_works_count",
        ),
        CheckConstraint(
            "files_total >= 0",
            name="ck_storage_migrations_files_total",
        ),
        CheckConstraint(
            "files_copied >= 0",
            name="ck_storage_migrations_files_copied",
        ),
        CheckConstraint(
            "files_skipped >= 0",
            name="ck_storage_migrations_files_skipped",
        ),
        CheckConstraint(
            "files_failed >= 0",
            name="ck_storage_migrations_files_failed",
        ),
        CheckConstraint(
            "bytes_total >= 0",
            name="ck_storage_migrations_bytes_total",
        ),
        CheckConstraint(
            "bytes_copied >= 0",
            name="ck_storage_migrations_bytes_copied",
        ),
        CheckConstraint(
            "bytes_skipped >= 0",
            name="ck_storage_migrations_bytes_skipped",
        ),
        CheckConstraint(
            "bytes_verified >= 0",
            name="ck_storage_migrations_bytes_verified",
        ),
        CheckConstraint(
            "cleanup_files_deleted >= 0",
            name="ck_storage_migrations_cleanup_files_deleted",
        ),
        CheckConstraint(
            "cleanup_files_skipped >= 0",
            name="ck_storage_migrations_cleanup_files_skipped",
        ),
        CheckConstraint(
            "cleanup_files_failed >= 0",
            name="ck_storage_migrations_cleanup_files_failed",
        ),
        CheckConstraint(
            "cleanup_bytes_freed >= 0",
            name="ck_storage_migrations_cleanup_bytes_freed",
        ),
        CheckConstraint(
            "failures_truncated IN (0, 1)",
            name="ck_storage_migrations_failures_truncated",
        ),
        CheckConstraint(
            "manifest_rel_name IS NULL OR manifest_rel_name LIKE 'mig_%.jsonl'",
            name="ck_storage_migrations_manifest_rel_name",
        ),
        CheckConstraint(
            "cleanup_status IN ('not_requested', 'pending', 'running', 'succeeded', "
            "'partial', 'failed', 'interrupted')",
            name="ck_storage_migrations_cleanup_status",
        ),
        CheckConstraint(
            "mode != 'switch_only' OR "
            "(source_policy = 'keep_source' AND cleanup_status = 'not_requested')",
            name="ck_storage_migrations_switch_only",
        ),
        CheckConstraint(
            "status = 'succeeded' OR cleanup_status = 'not_requested'",
            name="ck_storage_migrations_cleanup_requires_switch",
        ),
        CheckConstraint(
            "(status = 'succeeded' AND switched_at IS NOT NULL) OR "
            "(status != 'succeeded' AND switched_at IS NULL)",
            name="ck_storage_migrations_switched_at",
        ),
        Index(
            "uq_storage_migrations_active", text("(1)"), unique=True,
            sqlite_where=text("status IN ('running', 'switching')"),
        ),
        Index(
            "uq_storage_migrations_active_cleanup", text("(1)"), unique=True,
            sqlite_where=text("cleanup_status = 'running'"),
        ),
        Index("idx_storage_migrations_created", column("id").desc()),
        Index("idx_storage_migrations_status", "status", column("id").desc()),
        {"sqlite_autoincrement": True},
    )

    mode: Mapped[str]
    status: Mapped[str]
    source_path: Mapped[str]
    target_path: Mapped[str]
    source_policy: Mapped[str] = mapped_column(server_default="keep_source")
    conflict_policy: Mapped[str] = mapped_column(server_default="abort")
    verify_readback: Mapped[int] = mapped_column(server_default=text("1"))
    allow_missing_source_files: Mapped[int] = mapped_column(server_default=text("0"))
    same_filesystem: Mapped[int | None]
    target_vault_id: Mapped[str | None]
    current_stage: Mapped[str | None]
    works_total: Mapped[int] = mapped_column(server_default=text("0"))
    works_processed: Mapped[int] = mapped_column(server_default=text("0"))
    works_copied: Mapped[int] = mapped_column(server_default=text("0"))
    works_skipped: Mapped[int] = mapped_column(server_default=text("0"))
    works_failed: Mapped[int] = mapped_column(server_default=text("0"))
    orphan_works_count: Mapped[int] = mapped_column(server_default=text("0"))
    files_total: Mapped[int] = mapped_column(server_default=text("0"))
    files_copied: Mapped[int] = mapped_column(server_default=text("0"))
    files_skipped: Mapped[int] = mapped_column(server_default=text("0"))
    files_failed: Mapped[int] = mapped_column(server_default=text("0"))
    bytes_total: Mapped[int] = mapped_column(server_default=text("0"))
    bytes_copied: Mapped[int] = mapped_column(server_default=text("0"))
    bytes_skipped: Mapped[int] = mapped_column(server_default=text("0"))
    bytes_verified: Mapped[int] = mapped_column(server_default=text("0"))
    cleanup_files_deleted: Mapped[int] = mapped_column(server_default=text("0"))
    cleanup_files_skipped: Mapped[int] = mapped_column(server_default=text("0"))
    cleanup_files_failed: Mapped[int] = mapped_column(server_default=text("0"))
    cleanup_bytes_freed: Mapped[int] = mapped_column(server_default=text("0"))
    failures_json: Mapped[str] = mapped_column(server_default="[]")
    failures_truncated: Mapped[int] = mapped_column(server_default=text("0"))
    manifest_rel_name: Mapped[str | None]
    manifest_sha256: Mapped[str | None]
    cleanup_status: Mapped[str] = mapped_column(server_default="not_requested")
    cleanup_failures_json: Mapped[str] = mapped_column(server_default="[]")
    cleanup_error_message: Mapped[str | None]
    cleanup_started_at: Mapped[str | None]
    cleanup_finished_at: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    started_at: Mapped[str]
    switched_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]

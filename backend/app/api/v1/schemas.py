import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import (
    ACCOUNT_AUTH_STATUSES,
    DOWNLOAD_STATUSES,
    EVENT_CATEGORIES,
    EVENT_LEVELS,
    INTERACTION_SYNC_STATUSES,
)
from app.services.download_retry import RetryState
from app.services.quiet_hours import DEFAULT_TZ_OFFSET_MINUTES, parse_time_minutes

type AuthMode = Literal["local", "password"]
type AccountStatus = Literal[*ACCOUNT_AUTH_STATUSES]
type Source = Literal["like", "bookmark", "manual_url", "local_import"]
type WorkType = Literal["video", "image_album", "live_album", "unknown"]
type Availability = Literal[
    "active",
    "missing_from_source",
    "deleted_upstream",
    "private_upstream",
    "story_25_filtered",
    "restricted_upstream",
    "unknown",
]
type ArchiveStatus = Literal[
    "archived", "pending", "downloading", "partial", "metadata_only", "failed"
]
type RelationState = Literal["present", "removed_from_source"]
type InteractionSyncStatus = Literal[*INTERACTION_SYNC_STATUSES]
type InteractionSyncOutcome = Literal[
    "synced", "local_only", "upstream_unavailable", "sync_failed"
]
type AssetRole = Literal[
    "video_primary",
    "image_slide",
    "live_photo_video",
    "audio_bgm",
    "cover_origin",
    "cover_thumb",
    "author_avatar",
]
type AssetStatus = Literal["pending", "downloading", "ready", "failed", "unavailable"]
type JobScope = Literal[
    "all",
    "like",
    "bookmark",
    "collections",
    "single_collection",
    "manual_url",
    "retry_downloads",
    "creators",
    "single_creator",
]
type CreatorState = Literal["active", "unsubscribed", "merged"]
type JobStatus = Literal[
    "queued",
    "running",
    "paused_auth",
    "paused_verification",
    "succeeded",
    "partial_succeeded",
    "failed",
    "canceled",
]
type DownloadStatus = Literal[*DOWNLOAD_STATUSES]
type EventLevel = Literal[*EVENT_LEVELS]
type EventCategory = Literal[*EVENT_CATEGORIES]
type RecordId = Annotated[int, Field(ge=1, lt=2**63)]
type SourceBucket = Literal[
    "like", "bookmark", "collection", "manual_url", "local_import", "creator"
]
type CodecBucket = Literal["h264", "hevc", "other", "unknown"]
type AttentionRetryState = Literal["exhausted", "non_retryable", "paused_account"]


class RowModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class DashboardQuery(InputModel):
    account_id: RecordId | None = None
    days: Annotated[int, Field(ge=7, le=90)] = 30
    include_creator_scopes: bool = False
    scope: JobScope | None = None
    tz_offset_minutes: Annotated[int, Field(ge=-720, le=840)] = 0

    @field_validator("account_id", "days", "tz_offset_minutes", mode="before")
    @classmethod
    def validate_integer(cls, value: Any) -> Any:
        if isinstance(value, (bool, float)) or (
            isinstance(value, str) and not re.fullmatch(r"[+-]?[0-9]{1,20}", value)
        ):
            raise ValueError("Expected a decimal integer")
        return value


class DashboardSummary(BaseModel):
    total_works: int
    archived_works: int
    pending_or_failed_works: int
    metadata_only_works: int
    unavailable_works: int
    unavailable_retained_works: int
    total_collections: int
    total_creators: int = 0
    last_sync_at: str | None
    unacknowledged_events: int


class DashboardAttentionDownload(BaseModel):
    id: int
    job_id: int | None
    work_id: int
    aweme_id: str
    work_desc: str
    asset_id: int
    asset_role: AssetRole
    asset_sort_order: int
    account_id: int | None
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    status: Literal["failed", "url_expired"]
    retry_state: AttentionRetryState
    error_code: str | None
    last_error: str | None
    attempt_count: int
    max_attempts: int
    next_retry_at: str | None
    finished_at: str | None
    updated_at: str


class DashboardDownloads(BaseModel):
    queued: int
    running: int
    pending_retry: int
    scheduled_retry: int
    paused_account_retry: int
    exhausted: int
    non_retryable: int
    manual_attention: int
    attention_total: int
    attention_items: list[DashboardAttentionDownload]


class DashboardStorage(BaseModel):
    total_size_bytes: int
    by_work_type: dict[WorkType, int]
    library_total_bytes: int | None
    library_used_bytes: int | None
    library_free_bytes: int | None
    data_total_bytes: int | None
    data_used_bytes: int | None
    data_free_bytes: int | None
    same_filesystem: bool | None
    storage_status: Literal["online", "read_only", "offline"] = "online"
    storage_migration_active: bool = False


class DashboardDistributions(BaseModel):
    by_archive_status: dict[ArchiveStatus, int]
    by_work_type: dict[WorkType, int]
    by_source: dict[SourceBucket, int]
    by_availability: dict[Availability, int]
    by_codec: dict[CodecBucket, int]


class DashboardTrendPoint(BaseModel):
    date: str
    discovered: int
    archived: int


class DashboardTrend(BaseModel):
    days: int
    tz_offset_minutes: int
    points: list[DashboardTrendPoint]


class DashboardJobItem(RowModel):
    id: int
    account_id: int
    account_label: str = ""
    account_nickname: str | None = None
    account_archived_at: str | None = None
    scope: JobScope
    target_ref: str | None
    target_creator_nickname: str | None = None
    mode: Literal["incremental", "deep", "single"]
    trigger: Literal["scheduled", "manual", "startup_recovery"]
    status: JobStatus
    works_seen: int
    works_created: int
    works_updated: int
    works_disappeared: int
    assets_downloaded: int
    assets_failed: int
    current_stage: str | None
    error_code: str | None
    error_message: str | None
    started_at: str | None
    finished_at: str | None
    created_at: str


class DashboardResponse(BaseModel):
    generated_at: str
    account_id: int | None = None
    summary: DashboardSummary
    downloads: DashboardDownloads
    storage: DashboardStorage
    distributions: DashboardDistributions
    trend: DashboardTrend
    recent_jobs: list[DashboardJobItem]


class RetryInput(InputModel):
    account_id: RecordId | None = None


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class CursorSummary(RowModel):
    scope_key: str
    backfill_completed: bool
    backfill_cursor: str | None
    last_incremental_at: str | None
    last_deep_sync_at: str | None


class CredentialsMeta(BaseModel):
    present_keys: list[str] = Field(default_factory=list)
    missing_recommended_keys: list[str] = Field(default_factory=list)
    cookie_count: int | None = None
    fingerprint_sha256_8: str | None = None
    detected_format: str | None = None


class QuietHoursWindow(InputModel):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def validate_time(cls, value: str) -> str:
        parse_time_minutes(value)
        return value

    @model_validator(mode="after")
    def validate_distinct(self) -> "QuietHoursWindow":
        if self.start == self.end:
            raise ValueError("Quiet hours window start and end cannot be equal")
        return self


class AccountView(RowModel):
    archived_at: str | None = None
    is_archived: bool = False
    works_count: int = 0
    collections_count: int = 0
    creators_count: int = 0
    sync_creators_enabled: bool = False
    can_delete: bool = False
    id: int
    platform: str
    label: str
    adapter_name: str
    sec_uid: str | None
    uid: str | None
    nickname: str | None
    credentials_meta: CredentialsMeta = Field(default_factory=CredentialsMeta)
    credentials_updated_at: str | None
    auth_status: AccountStatus
    auth_status_reason: str | None
    last_health_check_at: str | None
    cooldown_until: str | None
    sync_enabled: bool
    sync_scopes: list[Literal["like", "bookmark", "collections", "creators"]] = Field(
        default_factory=list
    )
    poll_interval_minutes: int
    deep_sync_interval_days: int
    quiet_hours_enabled: bool = False
    quiet_hours: list[QuietHoursWindow] = Field(default_factory=list)
    quiet_hours_tz_offset_minutes: int = DEFAULT_TZ_OFFSET_MINUTES
    quiet_hours_active: bool = False
    quiet_hours_until: str | None = None
    sync_cursors: list[CursorSummary] = Field(default_factory=list)
    created_at: str
    updated_at: str


class JobView(RowModel):
    account_label: str = ""
    account_nickname: str | None = None
    account_archived_at: str | None = None
    id: int
    account_id: int
    scope: JobScope
    target_ref: str | None
    target_creator_nickname: str | None = None
    mode: Literal["incremental", "deep", "single"]
    trigger: Literal["scheduled", "manual", "startup_recovery"]
    status: JobStatus
    pages_fetched: int
    works_seen: int
    works_created: int
    works_updated: int
    works_disappeared: int
    assets_downloaded: int
    assets_failed: int
    current_stage: str | None
    error_code: str | None
    error_message: str | None
    started_at: str | None
    finished_at: str | None
    created_at: str


class DownloadView(RowModel):
    account_id: int | None = None
    error_code: str | None = None
    retry_scheduled: bool = False
    retry_state: RetryState = "none"
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    id: int
    job_id: int | None
    work_id: int
    asset_id: int
    status: DownloadStatus
    attempt_count: int
    max_attempts: int
    bytes_downloaded: int
    bytes_total: int | None
    next_retry_at: str | None
    last_error: str | None
    started_at: str | None
    finished_at: str | None
    created_at: str
    updated_at: str
    aweme_id: str = ""
    work_desc: str = ""
    asset_role: AssetRole | None = None
    asset_sort_order: int = 0


class EventView(RowModel):
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    id: int
    account_id: int | None
    job_id: int | None
    work_id: int | None
    level: EventLevel
    category: EventCategory
    code: str
    message: str
    detail: dict[str, Any] | None
    occurrence_count: int = 1
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    acknowledged_at: str | None
    created_at: str


class WorkAccountSummary(BaseModel):
    id: int
    label: str
    nickname: str | None
    archived_at: str | None
    sources: list[str]
    has_present_relation: bool


class WorkInteractionView(RowModel):
    account_id: int | None = None
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    liked: bool = False
    bookmarked: bool = False
    liked_updated_at: str | None = None
    bookmarked_updated_at: str | None = None
    liked_sync_status: InteractionSyncStatus = "local_only"
    bookmarked_sync_status: InteractionSyncStatus = "local_only"
    liked_synced_at: str | None = None
    bookmarked_synced_at: str | None = None
    last_sync_error: str | None = None
    updated_at: str | None = None


class WorkInteractionInput(InputModel):
    account_id: RecordId | None = None
    liked: bool | None = None
    bookmarked: bool | None = None

    @model_validator(mode="after")
    def validate_at_least_one(self) -> "WorkInteractionInput":
        if self.liked is None and self.bookmarked is None:
            raise ValueError("Specify at least one of liked or bookmarked")
        return self


class WorkInteractionSyncInput(InputModel):
    account_id: RecordId | None = None
    direction: Literal["auto", "pull", "push"] = "auto"


class WorkInteractionResult(BaseModel):
    work_id: int
    aweme_id: str
    availability: Availability
    account_id: int | None
    liked: bool
    bookmarked: bool
    liked_sync_status: InteractionSyncStatus
    bookmarked_sync_status: InteractionSyncStatus
    digg_count: int | None = None
    collect_count: int | None = None
    sync_outcome: InteractionSyncOutcome
    video_available: bool | None = None
    sync_error_code: str | None = None
    message: str | None = None
    interaction: WorkInteractionView
    interactions: list[WorkInteractionView] = Field(default_factory=list)


class WorkSummary(RowModel):
    accounts: list[WorkAccountSummary] = Field(default_factory=list)
    id: int
    platform: str
    aweme_id: str
    work_type: WorkType
    availability: Availability
    archive_status: ArchiveStatus
    is_stub: bool
    desc_text: str
    hashtags: list[str] = Field(default_factory=list)
    author_sec_uid: str | None
    author_uid: str | None
    author_unique_id: str | None
    author_nickname: str
    music_title: str | None
    published_at: str | None
    published_at_unix: int | None
    first_seen_at: str
    last_seen_at: str
    archived_at: str | None
    disappeared_at: str | None
    upstream_reason: str | None
    is_local_id: bool = False
    has_import_source: bool = False
    has_raw_initial: bool
    has_raw_latest: bool
    has_raw_tombstone: bool = False
    cover_thumb_url: str | None = None
    cover_origin_url: str | None = None
    author_avatar_url: str | None = None
    image_count: int
    live_photo_count: int
    duration_ms: int | None
    primary_codec: str | None
    primary_width: int | None
    primary_height: int | None
    primary_fps: float | None
    primary_bitrate: int | None
    total_size_bytes: int
    is_h265: bool
    share_url: str | None
    digg_count: int | None = None
    collect_count: int | None = None
    liked: bool = False
    bookmarked: bool = False
    liked_sync_status: InteractionSyncStatus | None = None
    bookmarked_sync_status: InteractionSyncStatus | None = None
    interactions: list[WorkInteractionView] = Field(default_factory=list)


class RelatedWork(RowModel):
    id: int
    state: RelationState
    sort_position: int | None
    first_seen_at: str
    last_seen_at: str
    removed_at: str | None


class WorkRelationView(RelatedWork):
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    account_id: int | None
    source_type: Source
    source_input_url: str | None


class MembershipView(RelatedWork):
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    collection_id: int
    account_id: int
    remote_id: str
    name: str
    collection_state: RelationState


class CreatorMembershipView(RelatedWork):
    account_id: int
    account_label: str | None = None
    account_nickname: str | None = None
    account_archived_at: str | None = None
    creator_id: int
    sec_uid: str | None
    nickname: str
    creator_state: CreatorState
    origin: Literal["remote_sync", "local_import", "hybrid"]
    is_local: bool
    has_remote_source: bool
    has_local_source: bool
    is_pinned: bool


class AssetView(RowModel):
    error_code: str | None = None
    attempt_count: int | None = None
    max_attempts: int | None = None
    next_retry_at: str | None = None
    retry_scheduled: bool = False
    retry_state: RetryState = "none"
    id: int
    role: AssetRole
    sort_order: int
    status: AssetStatus
    rel_path: str | None
    mime_type: str | None
    file_size_bytes: int | None
    sha256: str | None
    width: int | None
    height: int | None
    duration_ms: int | None
    video_codec: str | None
    audio_codec: str | None
    bitrate: int | None
    fps: float | None
    gear_name: str | None
    is_h265: bool
    last_error: str | None
    stream_url: str | None = None
    download_url: str | None = None


class Counts(BaseModel):
    digg: int | None = None
    comment: int | None = None
    collect: int | None = None
    share: int | None = None


class SnapshotView(RowModel):
    id: int
    reason: Literal["initial", "metadata_changed", "availability_changed", "tombstone"]
    availability: Availability
    desc_text: str | None
    author_nickname: str | None
    statistics: Counts = Field(default_factory=Counts)
    raw_sha256: str | None
    captured_at: str


class AuthorView(BaseModel):
    sec_uid: str | None
    uid: str | None
    unique_id: str | None
    nickname: str
    signature: str | None = None


class MusicView(BaseModel):
    id: str | None
    title: str | None
    author: str | None


class WorkDetail(WorkSummary):
    storage_rel_dir: str
    author: AuthorView
    music: MusicView
    statistics: Counts
    author_signature: str | None
    music_id: str | None
    music_author: str | None
    ip_label: str | None
    relations: list[WorkRelationView]
    creators: list[CreatorMembershipView] = Field(default_factory=list)
    collections: list[MembershipView]
    media_assets: list[AssetView]
    snapshots: list[SnapshotView]


class WorksPage(BaseModel):
    items: list[WorkSummary]
    total: int
    page: int | None
    page_size: int
    next_cursor: str | None


class CollectionView(RowModel):
    account_label: str = ""
    account_nickname: str | None = None
    account_archived_at: str | None = None
    id: int
    account_id: int
    remote_id: str
    name: str
    description: str | None
    state: RelationState
    reported_item_count: int | None
    first_seen_at: str
    last_seen_at: str
    removed_at: str | None
    updated_at: str
    archived_works: int = 0
    unavailable_works: int = 0
    last_sync_at: str | None = None
    cover_thumb_urls: list[str] = Field(default_factory=list)


def media_url(asset_id: int) -> str:
    return f"/api/v1/media/{asset_id}"


class StorageProbeInput(InputModel):
    path: str


class StorageMigrationInput(InputModel):
    target_path: str
    source_policy: Literal["keep_source", "delete_source"] = "keep_source"
    conflict_policy: Literal["abort", "skip"] = "abort"
    verify_readback: bool = True
    allow_missing_source_files: bool = False
    confirm_non_empty: bool = False
    confirm_mismatch: bool = False
    discard_staged_uploads: bool = False


class StorageSwitchInput(InputModel):
    target_path: str
    confirm_non_empty: bool = False
    confirm_mismatch: bool = False
    discard_staged_uploads: bool = False


class StorageResetInput(InputModel):
    confirm_non_empty: bool = False
    confirm_mismatch: bool = False
    discard_staged_uploads: bool = False


class StorageCleanupInput(InputModel):
    confirm_source_path: str


type StorageHealth = Literal["online", "read_only", "offline"]
type StorageSource = Literal["env_default", "database"]


class StorageDiskView(BaseModel):
    total_bytes: int | None
    used_bytes: int | None
    free_bytes: int | None


class StorageLibraryView(BaseModel):
    root: str | None
    available: bool
    writable: bool


class StorageBlockersView(BaseModel):
    active_sync_jobs: int
    active_download_tasks: int
    active_import_batches: int
    staged_upload_batches: list[int]


class StorageFailureView(BaseModel):
    code: str
    rel: str
    message: str


class StorageMigrationView(BaseModel):
    id: int
    mode: Literal["migrate", "switch_only"]
    status: Literal["running", "switching", "succeeded", "failed", "canceled", "interrupted"]
    source_policy: Literal["keep_source", "delete_source"]
    conflict_policy: Literal["abort", "skip"]
    verify_readback: bool
    allow_missing_source_files: bool
    same_filesystem: bool | None
    target_vault_id: str | None
    current_stage: str | None
    cancel_requested: bool = False
    works_total: int
    works_processed: int
    works_copied: int
    works_skipped: int
    works_failed: int
    orphan_works_count: int
    files_total: int
    files_copied: int
    files_skipped: int
    files_failed: int
    bytes_total: int
    bytes_copied: int
    bytes_skipped: int
    bytes_verified: int
    failures_truncated: bool
    error_code: str | None
    error_message: str | None
    started_at: str
    switched_at: str | None
    finished_at: str | None
    created_at: str
    updated_at: str
    cleanup_status: Literal[
        "not_requested", "pending", "running", "succeeded", "partial", "failed", "interrupted"
    ]
    cleanup_files_deleted: int
    cleanup_files_skipped: int
    cleanup_files_failed: int
    cleanup_bytes_freed: int
    cleanup_error_message: str | None
    cleanup_started_at: str | None
    cleanup_finished_at: str | None
    can_cleanup_source: bool
    cleanup_blocked_reason: str | None


class StorageMigrationDetailView(StorageMigrationView):
    source_path: str
    target_path: str
    failures: list[StorageFailureView]
    cleanup_failures: list[StorageFailureView]
    manifest_rel_name: str | None
    manifest_sha256: str | None


class StorageMigrationListResponse(Page[StorageMigrationDetailView]):
    pass


class StorageStatusView(BaseModel):
    source: StorageSource
    health: StorageHealth
    health_code: str | None
    health_message: str | None
    checked_at: str
    configured: bool
    configured_path: str
    default_path: str
    vault_id: str | None
    fs_type: str | None
    data_fs_type: str | None
    mount_point: str | None
    is_network_fs: bool | None
    supports_hardlink: bool | None
    library: StorageLibraryView
    data: StorageDiskView
    library_disk: StorageDiskView
    same_filesystem_as_data: bool | None
    works_count: int
    media_files_count: int
    media_total_bytes: int
    service_uid: int
    service_gid: int
    blockers: StorageBlockersView
    active_migration: StorageMigrationDetailView | None
    latest_migration: StorageMigrationDetailView | None


class StorageProbeView(BaseModel):
    valid: bool
    checked_at: str
    path: str | None = None
    exists: bool = False
    creatable: bool = False
    writable: bool = False
    read_only_fs: bool = False
    error_code: str | None = None
    error_message: str | None = None
    fs_type: str | None = None
    mount_point: str | None = None
    is_network_fs: bool | None = None
    supports_hardlink: bool | None = None
    max_file_bytes: int | None = None
    total_bytes: int | None = None
    used_bytes: int | None = None
    free_bytes: int | None = None
    vault_id: str | None = None
    is_empty: bool | None = None
    has_unrelated_entries: bool | None = None
    existing_works_count: int = 0
    works_count_truncated: bool = False
    db_ready_works_count: int = 0
    sample_checked_works: int = 0
    sample_matched_works: int = 0
    estimated_required_bytes: int | None = None
    reserve_bytes: int | None = None
    sufficient_space_for_migrate: bool | None = None
    requires_non_empty_confirmation: bool = False
    requires_mismatch_confirmation: bool = False
    service_uid: int
    service_gid: int
    warnings: list[str] = Field(default_factory=list)


class StorageMountView(StorageDiskView):
    path: str
    fs_type: str
    is_network_fs: bool
    read_only: bool
    is_current: bool
    is_same_fs_as_current: bool | None
    has_existing_library: bool
    writable_hint: bool
    warnings: list[str]


class StorageMountsResponse(BaseModel):
    mounts: list[StorageMountView]
    allowed_roots: list[str]
    checked_at: str


class StorageSwitchResponse(BaseModel):
    storage: StorageStatusView
    migration: StorageMigrationDetailView | None

export type AuthMode = 'local' | 'password'
export type AccountStatus = 'active' | 'unconfigured' | 'session_expired' | 'verification_required' | 'paused_manual' | 'error'
export type Source = 'like' | 'bookmark' | 'manual_url' | 'local_import' | 'creator'
export type WorkType = 'video' | 'image_album' | 'live_album' | 'unknown'
export type Availability = 'active' | 'missing_from_source' | 'deleted_upstream' | 'private_upstream' | 'story_25_filtered' | 'restricted_upstream' | 'unknown'
export type ArchiveStatus = 'archived' | 'pending' | 'downloading' | 'partial' | 'metadata_only' | 'failed'
export type RelationState = 'present' | 'removed_from_source'
export type InteractionSyncStatus = 'synced' | 'local_only' | 'pending_sync' | 'sync_failed' | 'upstream_unavailable'
export type InteractionSyncOutcome = 'synced' | 'local_only' | 'upstream_unavailable' | 'sync_failed'
export type AssetRole = 'video_primary' | 'image_slide' | 'live_photo_video' | 'audio_bgm' | 'cover_origin' | 'cover_thumb' | 'author_avatar'
export type AssetStatus = 'pending' | 'downloading' | 'ready' | 'failed' | 'unavailable'
export type JobScope = 'all' | 'like' | 'bookmark' | 'collections' | 'single_collection' | 'creators' | 'single_creator' | 'manual_url' | 'retry_downloads'
export type JobStatus = 'queued' | 'running' | 'paused_auth' | 'paused_verification' | 'succeeded' | 'partial_succeeded' | 'failed' | 'canceled'
export type RetryState = 'none' | 'scheduled' | 'paused_account' | 'exhausted' | 'non_retryable'
export type DownloadStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'url_expired' | 'canceled'
export type EventLevel = 'info' | 'warning' | 'error'
export type EventCategory = 'auth' | 'verification' | 'sync' | 'download' | 'availability' | 'system' | 'import'
export type SyncScope = 'like' | 'bookmark' | 'collections' | 'creators'
export type Sort = 'first_seen_desc' | 'published_desc' | 'published_asc' | 'disappeared_desc' | 'size_desc' | 'source_order' | 'random'
export type RawVariant = 'initial' | 'latest' | 'tombstone' | 'import_source'
export type CookieFormat = 'auto' | 'header' | 'cookie_editor_json' | 'storage_state_json' | 'netscape_txt'
export type Json = null | boolean | number | string | Json[] | { [key: string]: Json }
export type JsonObject = { [key: string]: Json }

export interface AuthView { auth_mode: AuthMode; authenticated: boolean; non_loopback_warning?: boolean }
export interface Health { status: string; version: string; auth_mode: AuthMode }
export interface ApiKeyView {
  id: number
  name: string
  key_prefix: string
  last_used_at: string | null
  revoked_at: string | null
}
export interface IssuedKey extends ApiKeyView { key: string }
export interface Stats {
  account_id: number | null
  total_works: number
  archived_works: number
  pending_or_failed_works: number
  pending_retry_downloads: number
  unavailable_works: number
  by_work_type: Record<WorkType, number>
  by_archive_status: Record<string, number>
  total_collections: number
  total_creators: number
  total_size_bytes: number
  data_free_bytes: number
  library_free_bytes: number
  last_sync_at: string | null
  unacknowledged_events: number
  storage_status?: StorageHealth
  storage_migration_active?: boolean
}

export type SourceBucket = Source | 'collection'
export type CodecBucket = 'h264' | 'hevc' | 'other' | 'unknown'
export type DashboardJobItem = Omit<JobView, 'pages_fetched'>

export interface DashboardAttentionDownload extends Pick<DownloadView,
  'id' | 'job_id' | 'work_id' | 'aweme_id' | 'work_desc' | 'asset_id' | 'asset_sort_order' |
  'account_id' | 'account_label' | 'account_nickname' | 'account_archived_at' | 'error_code' |
  'last_error' | 'attempt_count' | 'max_attempts' | 'next_retry_at' | 'finished_at' | 'updated_at'> {
  asset_role: AssetRole
  status: 'failed' | 'url_expired'
  retry_state: Extract<RetryState, 'exhausted' | 'non_retryable' | 'paused_account'>
}

export interface DashboardTrendPoint {
  date: string
  discovered: number
  archived: number
}

export interface DashboardStorage {
  total_size_bytes: number
  by_work_type: Record<WorkType, number>
  library_total_bytes: number | null
  library_used_bytes: number | null
  library_free_bytes: number | null
  data_total_bytes: number | null
  data_used_bytes: number | null
  data_free_bytes: number | null
  same_filesystem: boolean | null
  storage_status?: StorageHealth
  storage_migration_active?: boolean
}

export interface DashboardResponse {
  generated_at: string
  account_id: number | null
  summary: Pick<Stats, 'total_works' | 'archived_works' | 'pending_or_failed_works' | 'unavailable_works' |
    'total_collections' | 'total_creators' | 'last_sync_at' | 'unacknowledged_events'> & {
    metadata_only_works: number
    unavailable_retained_works: number
  }
  downloads: {
    queued: number
    running: number
    pending_retry: number
    scheduled_retry: number
    paused_account_retry: number
    exhausted: number
    non_retryable: number
    manual_attention: number
    attention_total: number
    attention_items: DashboardAttentionDownload[]
  }
  storage: DashboardStorage
  distributions: {
    by_archive_status: Record<ArchiveStatus, number>
    by_work_type: Record<WorkType, number>
    by_source: Record<SourceBucket, number>
    by_availability: Record<Availability, number>
    by_codec: Record<CodecBucket, number>
  }
  trend: { days: number; tz_offset_minutes: number; points: DashboardTrendPoint[] }
  recent_jobs: DashboardJobItem[]
}

export interface PageParams { page?: number; page_size?: number }
export interface Page<T> { items: T[]; total: number; page: number; page_size: number }
export interface CursorSummary {
  scope_key: string
  backfill_completed: boolean
  backfill_cursor: string | null
  last_incremental_at: string | null
  last_deep_sync_at: string | null
}
export interface CredentialsMeta {
  present_keys: string[]
  missing_recommended_keys: string[]
  cookie_count: number | null
  fingerprint_sha256_8: string | null
  detected_format: string | null
}
export interface AccountView {
  quiet_hours_enabled: boolean
  quiet_hours: QuietHoursWindow[]
  quiet_hours_tz_offset_minutes: number
  quiet_hours_active: boolean
  quiet_hours_until: string | null
  archived_at: string | null
  is_archived: boolean
  works_count: number
  collections_count: number
  creators_count: number
  sync_creators_enabled: boolean
  can_delete: boolean
  id: number
  platform: string
  label: string
  adapter_name: string
  sec_uid: string | null
  uid: string | null
  nickname: string | null
  credentials_meta: CredentialsMeta
  credentials_updated_at: string | null
  auth_status: AccountStatus
  auth_status_reason: string | null
  last_health_check_at: string | null
  cooldown_until: string | null
  sync_enabled: boolean
  sync_scopes: SyncScope[]
  poll_interval_minutes: number
  deep_sync_interval_days: number
  sync_cursors: CursorSummary[]
  created_at: string
  updated_at: string
}
export type QuietHoursWindow = { start: string; end: string }
export type AccountPatch = Partial<Pick<AccountView, 'label' | 'sec_uid' | 'sync_enabled' | 'sync_scopes' | 'poll_interval_minutes' | 'deep_sync_interval_days' | 'quiet_hours_enabled' | 'quiet_hours' | 'quiet_hours_tz_offset_minutes'>>
export type AccountCreate = AccountPatch & { adapter_name?: string }
export interface CredentialsInput {
  raw: string
  format?: CookieFormat
  user_agent?: string | null
  sec_uid?: string | null
  verify_now?: boolean
}
export interface RuntimeSettings {
  max_concurrent_sync_accounts: number
  account_sync_stagger_sec: number
  global_request_delay_min_sec: number
  global_request_delay_max_sec: number
  download_auto_retry_enabled: boolean
  download_max_attempts: number
  download_retry_base_delay_sec: number
  download_retry_max_delay_sec: number
  request_delay_min_sec: number
  request_delay_max_sec: number
  download_concurrency: number
  incremental_stop_threshold: number
  backfill_max_pages_per_run: number
  deep_max_pages_safety_limit: number
  max_video_size_mb: number
  max_other_asset_size_mb: number
  min_free_disk_mb: number
  download_video_audio_track: boolean
  download_author_avatar: boolean
  interaction_upstream_sync_enabled: boolean
  jitter_minutes: number
}
export interface JobView {
  account_label: string
  account_nickname: string | null
  account_archived_at: string | null
  id: number
  account_id: number
  scope: JobScope
  target_ref: string | null
  target_creator_nickname: string | null
  mode: 'incremental' | 'deep' | 'single'
  trigger: 'scheduled' | 'manual' | 'startup_recovery'
  status: JobStatus
  pages_fetched: number
  works_seen: number
  works_created: number
  works_updated: number
  works_disappeared: number
  assets_downloaded: number
  assets_failed: number
  current_stage: string | null
  error_code: string | null
  error_message: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}
export type JobInput = { account_id: number } & (
  | { scope: Exclude<JobScope, 'single_collection' | 'single_creator' | 'manual_url' | 'retry_downloads'>; mode?: 'incremental' | 'deep' | null; collection_id?: null }
  | { scope: 'single_creator'; mode?: CreatorSyncMode | null; creator_id: number }
  | { scope: 'single_collection'; mode?: 'incremental' | 'deep' | null; collection_id: number }
  | { scope: 'retry_downloads'; mode?: 'single' | null; collection_id?: null }
)
export interface JobQuery extends PageParams { account_id?: number; status?: JobStatus; scope?: JobScope }
export interface DownloadView {
  account_id: number | null
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  error_code: string | null
  retry_scheduled: boolean
  retry_state: RetryState
  id: number
  job_id: number | null
  work_id: number
  asset_id: number
  status: DownloadStatus
  attempt_count: number
  max_attempts: number
  bytes_downloaded: number
  bytes_total: number | null
  next_retry_at: string | null
  last_error: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
  aweme_id: string
  work_desc: string
  asset_role: AssetRole | null
  asset_sort_order: number
}
export interface DownloadQuery extends PageParams { account_id?: number; job_id?: number; retry_pending?: boolean; status?: DownloadStatus[] }
export interface EventView {
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  id: number
  account_id: number | null
  job_id: number | null
  work_id: number | null
  level: EventLevel
  category: EventCategory
  code: string
  message: string
  detail: JsonObject | null
  occurrence_count?: number
  first_seen_at?: string | null
  last_seen_at?: string | null
  acknowledged_at: string | null
  created_at: string
}
export interface EventQuery extends PageParams {
  account_id?: number
  level?: EventLevel
  category?: EventCategory
  unacknowledged_only?: boolean
}
export interface WorkAccountSummary {
  id: number
  label: string
  nickname: string | null
  archived_at: string | null
  sources: ('like' | 'bookmark' | 'collection' | 'manual_url')[]
  has_present_relation: boolean
}
export interface WorkInteractionView {
  account_id: number | null
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  liked: boolean
  bookmarked: boolean
  liked_updated_at: string | null
  bookmarked_updated_at: string | null
  liked_sync_status: InteractionSyncStatus
  bookmarked_sync_status: InteractionSyncStatus
  liked_synced_at: string | null
  bookmarked_synced_at: string | null
  last_sync_error: string | null
  updated_at: string | null
}
export interface WorkInteractionInput {
  account_id?: number | null
  liked?: boolean
  bookmarked?: boolean
}
export interface WorkInteractionSyncInput {
  account_id?: number | null
  direction?: 'auto' | 'pull' | 'push'
}
export interface WorkInteractionResult {
  work_id: number
  aweme_id: string
  availability: Availability
  account_id: number | null
  liked: boolean
  bookmarked: boolean
  liked_sync_status: InteractionSyncStatus
  bookmarked_sync_status: InteractionSyncStatus
  digg_count: number | null
  collect_count: number | null
  sync_outcome: InteractionSyncOutcome
  video_available: boolean | null
  sync_error_code: string | null
  message: string | null
  interaction: WorkInteractionView
  interactions: WorkInteractionView[]
}
export interface WorkInteractionEvent {
  id: number
  work_id: number
  aweme_id: string
  account_id: number | null
  liked: boolean
  bookmarked: boolean
  liked_sync_status: InteractionSyncStatus
  bookmarked_sync_status: InteractionSyncStatus
  availability: Availability
  digg_count: number | null
  collect_count: number | null
}
export interface WorkSummary {
  accounts: WorkAccountSummary[]
  id: number
  platform: string
  aweme_id: string
  work_type: WorkType
  availability: Availability
  archive_status: ArchiveStatus
  is_stub: boolean
  is_local_id: boolean
  has_import_source: boolean
  desc_text: string
  hashtags: string[]
  author_sec_uid: string | null
  author_uid: string | null
  author_unique_id: string | null
  author_nickname: string
  music_title: string | null
  published_at: string | null
  published_at_unix: number | null
  first_seen_at: string
  last_seen_at: string
  archived_at: string | null
  disappeared_at: string | null
  upstream_reason: string | null
  has_raw_initial: boolean
  has_raw_latest: boolean
  has_raw_tombstone: boolean
  cover_thumb_url: string | null
  cover_origin_url: string | null
  author_avatar_url: string | null
  image_count: number
  live_photo_count: number
  duration_ms: number | null
  primary_codec: string | null
  primary_width: number | null
  primary_height: number | null
  primary_fps: number | null
  primary_bitrate: number | null
  total_size_bytes: number
  is_h265: boolean
  share_url: string | null
  digg_count: number | null
  collect_count: number | null
  liked: boolean
  bookmarked: boolean
  liked_sync_status: InteractionSyncStatus | null
  bookmarked_sync_status: InteractionSyncStatus | null
  interactions: WorkInteractionView[]
}
interface RelatedWork {
  id: number
  state: RelationState
  sort_position: number | null
  first_seen_at: string
  last_seen_at: string
  removed_at: string | null
}
export interface WorkRelationView extends RelatedWork {
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  account_id: number | null
  source_type: Source
  source_input_url: string | null
}
export interface MembershipView extends RelatedWork {
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  collection_id: number
  account_id: number
  remote_id: string
  name: string
  collection_state: RelationState
}
export interface CreatorMembershipView extends RelatedWork {
  account_id: number
  account_label: string | null
  account_nickname: string | null
  account_archived_at: string | null
  creator_id: number
  sec_uid: string | null
  nickname: string
  creator_state: CreatorState
  origin: 'remote_sync' | 'local_import' | 'hybrid'
  is_local: boolean
  has_remote_source: boolean
  has_local_source: boolean
  is_pinned: boolean
}
export interface AssetView {
  error_code: string | null
  attempt_count: number | null
  max_attempts: number | null
  next_retry_at: string | null
  retry_scheduled: boolean
  retry_state: RetryState
  id: number
  role: AssetRole
  sort_order: number
  status: AssetStatus
  rel_path: string | null
  mime_type: string | null
  file_size_bytes: number | null
  sha256: string | null
  width: number | null
  height: number | null
  duration_ms: number | null
  video_codec: string | null
  audio_codec: string | null
  bitrate: number | null
  fps: number | null
  gear_name: string | null
  is_h265: boolean
  last_error: string | null
  stream_url: string | null
  download_url: string | null
}
export interface Counts { digg: number | null; comment: number | null; collect: number | null; share: number | null }
export interface SnapshotView {
  id: number
  reason: 'initial' | 'metadata_changed' | 'availability_changed' | 'tombstone'
  availability: Availability
  desc_text: string | null
  author_nickname: string | null
  statistics: Counts
  raw_sha256: string | null
  captured_at: string
}
export interface AuthorView {
  sec_uid: string | null
  uid: string | null
  unique_id: string | null
  nickname: string
  signature: string | null
}
export interface AuthorAggregate extends AuthorView { archived_works: number }
export interface MusicView { id: string | null; title: string | null; author: string | null }
export interface WorkDetail extends WorkSummary {
  storage_rel_dir: string
  author: AuthorView
  music: MusicView
  statistics: Counts
  author_signature: string | null
  music_id: string | null
  music_author: string | null
  ip_label: string | null
  relations: WorkRelationView[]
  creators: CreatorMembershipView[]
  collections: MembershipView[]
  media_assets: AssetView[]
  snapshots: SnapshotView[]
}
export interface WorksPage { items: WorkSummary[]; total: number; page: number | null; page_size: number; next_cursor: string | null }
export interface WorkFilters {
  q?: string
  account_id?: number
  source?: Source | 'all'
  creator_id?: number
  collection_id?: number
  include_removed_relations?: boolean
  availability?: Availability | 'all' | 'unavailable'
  archive_status?: ArchiveStatus | 'all'
  work_type?: WorkType | 'all'
  codec?: 'all' | 'h264' | 'hevc' | 'other'
  author_sec_uid?: string
  published_from?: string
  published_to?: string
  sort?: Sort
  seed?: number
}
export type WorksQuery = WorkFilters & { page_size?: number } & (
  | { page?: number; cursor?: never }
  | { page?: never; cursor: string }
)
export interface IngestView {
  status: 'already_archived' | 'relation_added' | 'queued'
  work_id: number
  aweme_id: string
  job_id: number | null
}
export interface CollectionView {
  account_label: string
  account_nickname: string | null
  account_archived_at: string | null
  id: number
  account_id: number
  remote_id: string
  name: string
  description: string | null
  state: RelationState
  reported_item_count: number | null
  first_seen_at: string
  last_seen_at: string
  removed_at: string | null
  updated_at: string
  archived_works: number
  unavailable_works: number
  last_sync_at: string | null
  cover_thumb_urls: string[]
}
export interface DownloadProgress extends Pick<DownloadView, 'id' | 'job_id' | 'account_id' | 'work_id' | 'asset_id' | 'bytes_downloaded' | 'bytes_total'> {
  task_id: number
  status: 'running'
}
export interface DownloadUpdate extends Pick<DownloadView, 'id' | 'job_id' | 'work_id' | 'asset_id' | 'status' | 'bytes_downloaded' | 'bytes_total' | 'last_error'
  | 'account_id' | 'attempt_count' | 'max_attempts' | 'next_retry_at' | 'error_code' | 'retry_scheduled' | 'retry_state'> {
  task_id: number
}

export type StorageHealth = 'online' | 'read_only' | 'offline'
export type StorageSource = 'env_default' | 'database'
export type StorageMigrationStatus = 'running' | 'switching' | 'succeeded' | 'failed' | 'canceled' | 'interrupted'
export type StorageCleanupStatus = 'not_requested' | 'pending' | 'running' | 'succeeded' | 'partial' | 'failed' | 'interrupted'
export type StorageSourcePolicy = 'keep_source' | 'delete_source'
export type StorageConflictPolicy = 'abort' | 'skip'

export interface StorageResetInput {
  confirm_non_empty?: boolean
  confirm_mismatch?: boolean
  discard_staged_uploads?: boolean
}

export interface StorageSwitchInput extends StorageResetInput {
  target_path: string
}

export interface StorageMigrationInput extends StorageSwitchInput {
  source_policy?: StorageSourcePolicy
  conflict_policy?: StorageConflictPolicy
  verify_readback?: boolean
  allow_missing_source_files?: boolean
}

export interface StorageCleanupInput {
  confirm_source_path: string
}

export interface StorageDiskView {
  total_bytes: number | null
  used_bytes: number | null
  free_bytes: number | null
}

export interface StorageFailureView {
  code: string
  rel: string
  message: string
}

export interface StorageMigrationView {
  id: number
  mode: 'migrate' | 'switch_only'
  status: StorageMigrationStatus
  source_policy: StorageSourcePolicy
  conflict_policy: StorageConflictPolicy
  verify_readback: boolean
  allow_missing_source_files: boolean
  same_filesystem: boolean | null
  target_vault_id: string | null
  current_stage: string | null
  cancel_requested?: boolean
  works_total: number
  works_processed: number
  works_copied: number
  works_skipped: number
  works_failed: number
  orphan_works_count: number
  files_total: number
  files_copied: number
  files_skipped: number
  files_failed: number
  bytes_total: number
  bytes_copied: number
  bytes_skipped: number
  bytes_verified: number
  failures_truncated: boolean
  error_code: string | null
  error_message: string | null
  started_at: string
  switched_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
  cleanup_status: StorageCleanupStatus
  cleanup_files_deleted: number
  cleanup_files_skipped: number
  cleanup_files_failed: number
  cleanup_bytes_freed: number
  cleanup_error_message: string | null
  cleanup_started_at: string | null
  cleanup_finished_at: string | null
  can_cleanup_source: boolean
  cleanup_blocked_reason: string | null
}

export interface StorageMigrationDetailView extends StorageMigrationView {
  source_path: string
  target_path: string
  failures: StorageFailureView[]
  cleanup_failures: StorageFailureView[]
  manifest_rel_name: string | null
  manifest_sha256: string | null
}

export type StorageMigrationListResponse = Page<StorageMigrationDetailView>

export interface StorageStatusView {
  source: StorageSource
  health: StorageHealth
  health_code: string | null
  health_message: string | null
  checked_at: string
  configured: boolean
  configured_path: string
  default_path: string
  vault_id: string | null
  fs_type: string | null
  data_fs_type: string | null
  mount_point: string | null
  is_network_fs: boolean | null
  supports_hardlink: boolean | null
  library: { root: string | null; available: boolean; writable: boolean }
  data: StorageDiskView
  library_disk: StorageDiskView
  same_filesystem_as_data: boolean | null
  works_count: number
  media_files_count: number
  media_total_bytes: number
  service_uid: number
  service_gid: number
  blockers: {
    active_sync_jobs: number
    active_download_tasks: number
    active_import_batches: number
    staged_upload_batches: number[]
  }
  active_migration: StorageMigrationDetailView | null
  latest_migration: StorageMigrationDetailView | null
}

export interface StorageProbeView extends StorageDiskView {
  valid: boolean
  checked_at: string
  path: string | null
  exists: boolean
  creatable: boolean
  writable: boolean
  read_only_fs: boolean
  error_code: string | null
  error_message: string | null
  fs_type: string | null
  mount_point: string | null
  is_network_fs: boolean | null
  supports_hardlink: boolean | null
  max_file_bytes: number | null
  vault_id: string | null
  is_empty: boolean | null
  has_unrelated_entries: boolean | null
  existing_works_count: number
  works_count_truncated: boolean
  db_ready_works_count: number
  sample_checked_works: number
  sample_matched_works: number
  estimated_required_bytes: number | null
  reserve_bytes: number | null
  sufficient_space_for_migrate: boolean | null
  requires_non_empty_confirmation: boolean
  requires_mismatch_confirmation: boolean
  service_uid: number
  service_gid: number
  warnings: string[]
}

export interface StorageMountView extends StorageDiskView {
  path: string
  fs_type: string
  is_network_fs: boolean
  read_only: boolean
  is_current: boolean
  is_same_fs_as_current: boolean | null
  has_existing_library: boolean
  writable_hint: boolean
  warnings: string[]
}

export interface StorageMountsResponse {
  mounts: StorageMountView[]
  allowed_roots: string[]
  checked_at: string
}

export interface StorageSwitchResponse {
  storage: StorageStatusView
  migration: StorageMigrationDetailView | null
}

export interface StorageProgressEvent extends Pick<StorageMigrationView,
  'id' | 'cancel_requested' | 'files_total' | 'files_copied' | 'files_skipped' | 'files_failed' | 'bytes_total' | 'bytes_copied' |
  'bytes_skipped' | 'bytes_verified' | 'works_processed' | 'works_copied' | 'works_skipped' | 'works_failed'> {
  current_stage: 'copying'
}

export interface StorageLocationEvent {
  source: StorageSource
  health: StorageHealth
  code: string | null
  vault_id: string | null
  checked_at: string
}

export interface StreamEvents {
  'job.updated': JobView
  'download.updated': DownloadUpdate
  'download.progress': DownloadProgress
  'work.archived': { id: number; work_id: number; aweme_id: string; archive_status: ArchiveStatus }
  'work.interaction_updated': WorkInteractionEvent
  'account.status_changed': Pick<AccountView, 'id' | 'auth_status' | 'auth_status_reason' | 'archived_at'> & { account_id: number }
  'creator.updated': { id: number; creator_id: number; account_id: number; state: CreatorState }
  'creator.merged': { id: number; creator_id: number; account_id: number; merged_from_creator_id: number; merged_into_creator_id: number }
  'account.deleted': { id: number; account_id: number }
  'event.created': EventView
  'import.updated': ImportBatchView
  'import.progress': ImportProgressEvent
  'storage.migration.progress': StorageProgressEvent
  'storage.migration.updated': StorageMigrationView
  'storage.location.updated': StorageLocationEvent
  'resync.required': Record<string, never>
}
export type StreamEvent = { [K in keyof StreamEvents]: { name: K; data: StreamEvents[K] } }[keyof StreamEvents]

export type ImportMode = 'upload' | 'directory'
export type ImportBatchStatus = 'uploading' | 'scanning' | 'preview_ready' | 'queued' | 'running' | 'succeeded'
  | 'partial_succeeded' | 'failed' | 'canceled' | 'expired'
export type ImportFormat = 'dy_vault' | 'douyin_raw' | 'ytdlp_info' | 'flat_json' | 'nfo_xml' | 'sidecar_txt' | 'pure_media' | 'unknown'
export type ImportMatchStatus = 'new' | 'merge_missing' | 'duplicate_skip' | 'conflict' | 'error'
export type ImportMatchFilter = ImportMatchStatus | 'importable' | 'issue'
export type ImportCommitStatus = 'pending' | 'running' | 'imported' | 'merged' | 'skipped' | 'failed' | 'canceled'

export interface ImportConfig {
  directory_scan_enabled: boolean
  scan_root_display: '/import' | null
  max_upload_file_mb: number
  max_upload_batch_mb: number
  max_upload_files: number
  max_upload_chunk_files: number
  scan_max_files: number
  preview_ttl_hours: number
  supported_extensions: string[]
}

export interface ImportDirectoryEntry {
  name: string
  subpath: string
  direct_file_count: number
  direct_subdir_count: number
}

export interface ImportDirectoryListing {
  subpath: string
  parent_subpath: string | null
  entries: ImportDirectoryEntry[]
  direct_file_count: number
}

export type ImportTargetMode = 'library' | 'creator'
export type ImportCreatorStrategy = 'auto_dir' | 'single_creator'
export type ImportCreatorAction = 'match_existing' | 'create_local' | 'unassigned'
export type ImportCreatorSource = 'sidecar_sec_uid' | 'sidecar_nickname' | 'dir_sec_uid' | 'dir_name' | 'unassigned'

export interface ImportCreatorOptions {
  target_mode?: ImportTargetMode
  target_account_id?: number | null
  creator_strategy?: ImportCreatorStrategy | null
  default_creator_id?: number | null
  default_creator_name?: string | null
  strip_upload_root?: boolean | null
}
export interface ImportUploadInput extends ImportCreatorOptions { note?: string | null }
export interface ImportScanInput extends ImportUploadInput { subpath?: string; recursive?: boolean }
export interface ImportCommitInput { attach_relation_on_duplicate?: boolean; attach_creator_on_duplicate?: boolean }
export type ImportCreatorConfigPatch = Omit<ImportCreatorOptions, 'target_mode' | 'target_account_id'> & { clear_item_overrides?: boolean }
export type ImportCreatorOverride = { creator_id: number } | { create_name: string } | { unassigned: true } | { reset: true }
export type ImportCreatorRemap = ({ source_group_key: string } | { item_ids: number[] }) &
  ({ target_creator_id: number } | Exclude<ImportCreatorOverride, { creator_id: number }>) & { auto_select?: boolean }

export interface ImportCommittedCreator {
  id: number
  nickname: string
  is_local: boolean
  kind: CreatorKind
  state: CreatorState
  works_attached: number
}
export interface ImportCreatorGroup {
  creator_group_key: string
  creator_action: ImportCreatorAction
  target_creator_id: number | null
  target_creator_name: string | null
  target_creator_nickname: string | null
  target_creator_state: CreatorState | null
  target_creator_is_local: boolean | null
  items_total: number
  items_new: number
  items_merge: number
  items_duplicate: number
  items_conflict: number
  items_error: number
  items_selected: number
  items_selected_importable: number
  items_attachable_duplicate: number
  detected_sec_uids: string[]
}

export interface ImportBatchView extends Required<ImportCreatorOptions> {
  target_account_label: string | null
  items_unassigned_creator: number
  creator_groups_count: number
  committed_creators: ImportCommittedCreator[]
  id: number
  mode: ImportMode
  status: ImportBatchStatus
  source_subpath: string | null
  recursive: boolean
  note: string | null
  uploaded_files: number
  uploaded_bytes: number
  scanned_entries: number
  scanned_files: number
  ignored_files: number
  preview_truncated: boolean
  truncation_reason: string | null
  items_total: number
  items_new: number
  items_merge: number
  items_duplicate: number
  items_conflict: number
  items_error: number
  items_selected: number
  items_processed: number
  items_imported: number
  items_merged: number
  items_skipped: number
  items_failed: number
  bytes_total: number
  bytes_copied: number
  current_stage: string | null
  current_label: string | null
  error_code: string | null
  error_message: string | null
  warnings: string[]
  expires_at: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
  updated_at: string
}

type ImportAssetKey = { role: AssetRole; sort_order: number }

export interface ImportItemFileView {
  rel_path: string
  role: AssetRole | null
  sort_order: number
  extension: string | null
  mime_type: string | null
  file_size_bytes: number
}

export interface ImportItemDiffView {
  existing_work_id: number | null
  existing_aweme_id: string | null
  missing_assets: ImportAssetKey[]
  existing_assets: ImportAssetKey[]
  missing_fields: string[]
  will_write_raw_initial: boolean
  will_write_raw_latest: boolean
  will_write_import_source: boolean
  will_attach_creator: boolean
}

export interface ImportItemView {
  detected_creator_source: ImportCreatorSource | null
  detected_creator_sec_uid: string | null
  detected_creator_name: string | null
  creator_group_key: string | null
  creator_action: ImportCreatorAction | null
  target_creator_id: number | null
  target_creator_name: string | null
  target_creator_nickname: string | null
  has_creator_override: boolean
  id: number
  batch_id: number
  group_key: string
  detected_aweme_id: string | null
  effective_aweme_id: string | null
  id_source: string | null
  is_local_id: boolean
  detected_format: ImportFormat
  confidence: number
  work_type: WorkType
  match_status: ImportMatchStatus
  match_reason: string | null
  matched_work_id: number | null
  selected: boolean
  commit_status: ImportCommitStatus
  committed_work_id: number | null
  display_title: string
  author_nickname: string
  published_at: string | null
  total_source_bytes: number
  primary_sha256: string | null
  parsed_metadata: JsonObject
  metadata_only: boolean
  overrides: JsonObject | null
  files: ImportItemFileView[]
  diff: ImportItemDiffView
  warnings: string[]
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}

export interface ImportUploadResult {
  batch_id: number
  accepted_count: number
  uploaded_files: number
  uploaded_bytes: number
}

export interface ImportBulkSelectResult {
  items_selected: number
  batch: ImportBatchView
}

export type ImportProgressEvent = { id: number; batch_id: number } & (
  | Pick<ImportBatchView, 'scanned_entries' | 'scanned_files'>
    & Partial<Pick<ImportBatchView, 'ignored_files' | 'current_label'>> & { status: 'scanning'; current_stage: string }
  | Pick<ImportBatchView, 'items_processed' | 'items_imported' | 'items_merged' | 'items_skipped' | 'items_failed' | 'bytes_copied'>
    & { status: 'running'; current_stage: string; current_label: string }
)

export interface ImportBatchQuery extends PageParams {
  status?: ImportBatchStatus
  mode?: ImportMode
}

export interface ImportItemQuery extends PageParams {
  creator_group_key?: string
  match_status?: ImportMatchFilter
  commit_status?: ImportCommitStatus
  detected_format?: ImportFormat
  selected?: boolean
  edited_only?: boolean
  q?: string
}

export interface ImportItemPatch {
  creator_override?: ImportCreatorOverride
  selected?: boolean
  reset_overrides?: boolean
  overrides?: Partial<{
    aweme_id: string | null
    title: string | null
    display_title: string | null
    desc_text: string | null
    author_nickname: string | null
    published_at: string | null
    share_url: string | null
    hashtags: string[] | null
    work_type: WorkType | null
  }>
}

export interface ImportBulkSelectInput extends Pick<ImportItemQuery, 'match_status' | 'detected_format' | 'q' | 'creator_group_key'> {
  action: 'select_all' | 'deselect_all' | 'select_new' | 'select_importable'
  item_ids?: number[]
}

export type CreatorKind = 'online' | 'local'
export type CreatorState = 'active' | 'unsubscribed' | 'merged'
export type CreatorUpstreamStatus = 'unknown' | 'normal' | 'private' | 'banned' | 'not_found'
export type CreatorSyncMode = 'incremental' | 'deep'
export type CreatorSort = 'works_desc' | 'created_desc' | 'name_asc' | 'last_sync_desc'
export interface CreatorQuery extends PageParams {
  account_id?: number
  q?: string
  kind?: CreatorKind | 'all' | 'remote'
  sync_enabled?: boolean
  include_unsubscribed?: boolean
  sort?: CreatorSort
}
export interface CreatorView {
  id: number
  account_id: number
  account_label: string
  account_nickname: string | null
  account_archived_at: string | null
  platform: string
  kind: CreatorKind
  sec_uid: string | null
  uid: string | null
  unique_id: string | null
  nickname: string
  signature: string | null
  origin: 'manual_url' | 'following' | 'local_import'
  state: CreatorState
  upstream_status: CreatorUpstreamStatus
  sync_enabled: boolean
  is_private: boolean
  reported_aweme_count: number | null
  follower_count: number | null
  note: string | null
  avatar_url: string | null
  cover_thumb_urls: string[]
  total_works: number
  archived_works: number
  remote_works: number
  local_works: number
  unavailable_works: number
  profile_synced_at: string | null
  last_incremental_at: string | null
  last_deep_sync_at: string | null
  backfill_completed: boolean
  last_import_at: string | null
  unsubscribed_at: string | null
  merged_into_creator_id: number | null
  merged_at: string | null
  created_at: string
  updated_at: string
}
export interface CreatorProfile {
  sec_uid: string
  uid: string | null
  unique_id: string | null
  nickname: string
  signature: string | null
  avatar_preview_url: string | null
  aweme_count: number | null
  follower_count: number | null
  is_private: boolean
  is_banned: boolean
}
export interface ResolveCreatorInput { account_id: number; input_text: string; bind_creator_id?: number }
export interface ResolveCreatorView extends CreatorProfile {
  existing_creator: CreatorView | null
  local_match_creator: CreatorView | null
  source_works_count: number | null
  overlap_works_count: number | null
}
export interface FollowingItem extends CreatorProfile {
  already_subscribed: boolean
  creator_id: number | null
  creator_state: CreatorState | null
  local_match_creator_id: number | null
}
export interface FollowingView {
  account_id: number
  items: FollowingItem[]
  next_cursor: string | null
  has_more: boolean
  total: number | null
}
type PendingCreatorSync = { job_id: number | null; sync_enqueue_error: string | null }
export type CreatorCreateInput = {
  account_id: number
  sync_enabled?: boolean
  sync_now?: boolean
  note?: string | null
} & ({ input_text: string } | { local_nickname: string })
export type CreatorCreateResult = PendingCreatorSync & {
  status: 'created' | 'reactivated' | 'already_exists'
  creator: CreatorView
}
export type CreatorBatchInput = {
  account_id: number
  origin?: 'following'
  sync_enabled?: boolean
  sync_now?: boolean
  items: Array<Pick<CreatorProfile, 'sec_uid' | 'nickname' | 'uid' | 'unique_id' | 'signature' | 'follower_count' | 'is_private'>
    & { reported_aweme_count: number | null }>
}
export type CreatorBatchResult = PendingCreatorSync & {
  created_count: number
  reactivated_count: number
  already_exists_count: number
  items: CreatorView[]
}
export type CreatorPatch = Partial<Pick<CreatorView, 'nickname' | 'note' | 'sync_enabled'>> & { reactivate?: boolean }
export interface CreatorBindInput {
  input_text: string
  merge_if_exists?: boolean
  keep_local_nickname?: boolean
  sync_enabled?: boolean
  sync_now?: boolean
}
export interface CreatorMergeResult {
  creator: CreatorView
  merged_from_creator_id: number
  moved_works: number
  deduplicated_works: number
  reactivated_target: boolean
}
export type CreatorBindResult = Omit<CreatorMergeResult, 'reactivated_target' | 'merged_from_creator_id'> & PendingCreatorSync & {
  action: 'bound' | 'merged'
  merged_from_creator_id: number | null
}

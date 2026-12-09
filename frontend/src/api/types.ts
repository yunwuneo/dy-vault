export type AuthMode = 'local' | 'password'
export type AccountStatus = 'active' | 'unconfigured' | 'session_expired' | 'verification_required' | 'paused_manual' | 'error'
export type Source = 'like' | 'bookmark' | 'manual_url'
export type WorkType = 'video' | 'image_album' | 'live_album' | 'unknown'
export type Availability = 'active' | 'missing_from_source' | 'deleted_upstream' | 'private_upstream' | 'story_25_filtered' | 'restricted_upstream' | 'unknown'
export type ArchiveStatus = 'archived' | 'pending' | 'downloading' | 'partial' | 'metadata_only' | 'failed'
export type RelationState = 'present' | 'removed_from_source'
export type AssetRole = 'video_primary' | 'image_slide' | 'live_photo_video' | 'audio_bgm' | 'cover_origin' | 'cover_thumb' | 'author_avatar'
export type AssetStatus = 'pending' | 'downloading' | 'ready' | 'failed' | 'unavailable'
export type JobScope = 'all' | 'like' | 'bookmark' | 'collections' | 'single_collection' | 'manual_url' | 'retry_downloads'
export type JobStatus = 'queued' | 'running' | 'paused_auth' | 'paused_verification' | 'succeeded' | 'partial_succeeded' | 'failed' | 'canceled'
export type DownloadStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'url_expired' | 'canceled'
export type EventLevel = 'info' | 'warning' | 'error'
export type EventCategory = 'auth' | 'verification' | 'sync' | 'download' | 'availability' | 'system'
export type SyncScope = 'like' | 'bookmark' | 'collections'
export type Sort = 'first_seen_desc' | 'published_desc' | 'published_asc' | 'disappeared_desc' | 'size_desc' | 'source_order'
export type RawVariant = 'initial' | 'latest' | 'tombstone'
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
  total_works: number
  archived_works: number
  pending_or_failed_works: number
  unavailable_works: number
  by_work_type: Record<WorkType, number>
  by_archive_status: Record<string, number>
  total_collections: number
  total_size_bytes: number
  data_free_bytes: number
  library_free_bytes: number
  last_sync_at: string | null
  unacknowledged_events: number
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
export type AccountPatch = Partial<Pick<AccountView, 'label' | 'sec_uid' | 'sync_enabled' | 'sync_scopes' | 'poll_interval_minutes' | 'deep_sync_interval_days'>>
export interface CredentialsInput {
  raw: string
  format?: CookieFormat
  user_agent?: string | null
  sec_uid?: string | null
  verify_now?: boolean
}
export interface RuntimeSettings {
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
  jitter_minutes: number
}
export interface JobView {
  id: number
  account_id: number
  scope: JobScope
  target_ref: string | null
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
  | { scope: Exclude<JobScope, 'single_collection' | 'manual_url' | 'retry_downloads'>; mode?: 'incremental' | 'deep' | null; collection_id?: null }
  | { scope: 'single_collection'; mode?: 'incremental' | 'deep' | null; collection_id: number }
  | { scope: 'retry_downloads'; mode?: 'single' | null; collection_id?: null }
)
export interface JobQuery extends PageParams { status?: JobStatus; scope?: JobScope }
export interface DownloadView {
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
export interface DownloadQuery extends PageParams { status?: DownloadStatus[] }
export interface EventView {
  id: number
  account_id: number | null
  job_id: number | null
  work_id: number | null
  level: EventLevel
  category: EventCategory
  code: string
  message: string
  detail: JsonObject | null
  acknowledged_at: string | null
  created_at: string
}
export interface EventQuery extends PageParams {
  level?: EventLevel
  category?: EventCategory
  unacknowledged_only?: boolean
}
export interface WorkSummary {
  id: number
  platform: string
  aweme_id: string
  work_type: WorkType
  availability: Availability
  archive_status: ArchiveStatus
  is_stub: boolean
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
  account_id: number
  source_type: Source
  source_input_url: string | null
}
export interface MembershipView extends RelatedWork {
  collection_id: number
  account_id: number
  remote_id: string
  name: string
  collection_state: RelationState
}
export interface AssetView {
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
  collections: MembershipView[]
  media_assets: AssetView[]
  snapshots: SnapshotView[]
}
export interface WorksPage { items: WorkSummary[]; total: number; page: number | null; page_size: number; next_cursor: string | null }
export interface WorkFilters {
  q?: string
  account_id?: number
  source?: Source | 'all'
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
export interface DownloadUpdate extends Pick<DownloadView, 'id' | 'job_id' | 'work_id' | 'asset_id' | 'status' | 'bytes_downloaded' | 'bytes_total' | 'last_error'> {
  task_id: number
}
export type DownloadProgress = Omit<DownloadUpdate, 'last_error' | 'status'> & { status: 'running' }
export interface StreamEvents {
  'job.updated': JobView
  'download.updated': DownloadUpdate
  'download.progress': DownloadProgress
  'work.archived': { id: number; work_id: number; aweme_id: string; archive_status: ArchiveStatus }
  'account.status_changed': Pick<AccountView, 'id' | 'auth_status' | 'auth_status_reason'> & { account_id: number }
  'event.created': EventView
  'resync.required': Record<string, never>
}
export type StreamEvent = { [K in keyof StreamEvents]: { name: K; data: StreamEvents[K] } }[keyof StreamEvents]

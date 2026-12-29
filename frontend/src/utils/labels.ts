import type {
  AccountStatus, ArchiveStatus, AssetRole, AssetStatus, Availability, DashboardJobItem, DownloadStatus, EventCategory,
  EventLevel, ImportBatchStatus, ImportCommitStatus, ImportFormat, ImportMatchStatus, ImportMode,
  JobScope, JobStatus, JobView, Sort, Source, StorageCleanupStatus, StorageHealth, StorageMigrationStatus, WorkType,
} from '../api/types'
import { formatNumber } from './format'

export const accountLabels: Record<AccountStatus, string> = {
  active: '正常', unconfigured: '待配置', paused_manual: '已暂停',
  session_expired: '登录过期', verification_required: '需人工验证', error: '异常',
}
export const availabilityLabels: Record<Availability, string> = {
  active: '可访问', missing_from_source: '列表消失', deleted_upstream: '上游已删',
  private_upstream: '已设私密', story_25_filtered: '日常过期', restricted_upstream: '访问受限', unknown: '状态未知',
}
export const archiveLabels: Record<ArchiveStatus, string> = {
  archived: '已归档', downloading: '下载中', pending: '排队中', partial: '部分完成', metadata_only: '仅元数据', failed: '失败',
}
export const workLabels: Record<WorkType, string> = { video: '视频', image_album: '图文', live_album: '实况', unknown: '未知' }
export const assetLabels: Record<AssetRole, string> = {
  video_primary: '主视频', image_slide: '图片', live_photo_video: '实况片段', audio_bgm: '背景音乐',
  cover_origin: '原始封面', cover_thumb: '列表缩略图', author_avatar: '作者头像',
}
export const assetStatusLabels: Record<AssetStatus, string> = {
  ready: '已就绪', downloading: '下载中', pending: '待下载', failed: '失败', unavailable: '不可用',
}
export const jobLabels: Record<JobStatus, string> = {
  queued: '排队中', running: '运行中', paused_auth: '鉴权暂停', paused_verification: '验证熔断',
  succeeded: '已完成', partial_succeeded: '部分成功', failed: '失败', canceled: '已取消',
}
export const scopeLabels: Record<JobScope, string> = {
  all: '全部已启用维度', like: '点赞', bookmark: '默认收藏', collections: '全部收藏夹',
  single_collection: '单个收藏夹', creators: '全部博主', single_creator: '单个博主', manual_url: '单链归档', retry_downloads: '失败重试',
}

export function syncCursorLabel(key: string) {
  if (key.startsWith('creator:')) return `博主 #${key.slice('creator:'.length)}`
  if (key.startsWith('collection:')) return '收藏夹'
  return Object.hasOwn(scopeLabels, key) ? scopeLabels[key as JobScope] : '同步来源'
}

const jobStages: Record<string, string> = {
  starting: '正在准备', downloading: '正在下载媒体', canceling: '正在取消',
  like: '正在同步点赞', bookmark: '正在同步默认收藏', collections: '正在同步收藏夹',
  creators: '正在同步博主', single_creator: '正在同步博主',
  single_collection: '正在同步收藏夹', retry_failed: '正在准备重试', auto_retry: '正在准备自动重试',
}

export function formatJobStage(stage: string | null | undefined): string {
  if (stage?.startsWith('creator:')) return '正在同步博主'
  if (stage?.startsWith('collection:')) return '正在同步收藏夹'
  if (stage?.startsWith('retry_work:')) return '正在准备重试作品'
  const label = stage && Object.hasOwn(jobStages, stage) ? jobStages[stage] : undefined
  return label ?? '正在处理'
}

export function formatJobSummary(job: Pick<JobView, 'status' | 'pages_fetched' | 'works_seen' | 'works_created' |
  'works_updated' | 'works_disappeared' | 'assets_downloaded' | 'assets_failed' | 'current_stage' | 'error_code'> | DashboardJobItem): string {
  if (job.status === 'queued') return '等待执行'
  if (job.status === 'running') {
    const pages = 'pages_fetched' in job ? job.pages_fetched : 0
    const progress = pages > 0 ? `已读取 ${formatNumber(pages)} 页` : job.works_seen > 0 ? `已检查 ${formatNumber(job.works_seen)} 件作品` : ''
    return [formatJobStage(job.current_stage), progress].filter(Boolean).join(' · ')
  }
  if (job.status === 'paused_auth') return '账号登录态需要处理，同步已暂停'
  if (job.status === 'paused_verification') return '等待人工验证，同步已暂停'
  if (job.status === 'canceled') return '任务已取消'
  const details = [
    job.works_created > 0 && `新发现 ${formatNumber(job.works_created)} 件`,
    job.works_updated > 0 && `更新 ${formatNumber(job.works_updated)} 件`,
    job.works_disappeared > 0 && `${formatNumber(job.works_disappeared)} 件从来源消失`,
    job.assets_downloaded > 0 && `下载 ${formatNumber(job.assets_downloaded)} 个媒体`,
    job.assets_failed > 0 && `${formatNumber(job.assets_failed)} 个媒体下载失败`,
  ].filter(Boolean)
  if (job.status === 'failed' || job.status === 'partial_succeeded') {
    const status = job.error_code ? errorText(job.error_code, jobLabels[job.status]).split('。')[0] : jobLabels[job.status]
    return [status, ...details].join(' · ')
  }
  return details.length ? details.join(' · ') : '已完成，未发现新变更'
}
export const sourceLabels: Record<Source, string> = { like: '点赞', bookmark: '默认收藏', manual_url: '手动入库', local_import: '本地导入', creator: '博主作品' }
export const modeLabels = { incremental: '增量', deep: '深扫', single: '单次' }
export const triggerLabels = { scheduled: '定时', manual: '手动', startup_recovery: '启动恢复' }
export const downloadLabels: Record<DownloadStatus, string> = {
  queued: '排队中', running: '下载中', succeeded: '已完成', failed: '失败', url_expired: '链接已过期', canceled: '已取消',
}
export const levelLabels: Record<EventLevel, string> = { info: '信息', warning: '警告', error: '错误' }
export const eventCategoryLabels: Record<EventCategory, string> = {
  auth: '登录态', verification: '安全验证', sync: '同步', download: '下载', availability: '失效变更', system: '系统', import: '本地导入',
}
export const sortLabels: Record<Sort, string> = {
  first_seen_desc: '最近发现', published_desc: '最新发布', published_asc: '最早发布',
  disappeared_desc: '最近失效', size_desc: '体积最大', source_order: '源列表顺序',
  random: '随机推荐',
}
export const hevcCodecs = new Set(['hevc', 'h265', 'bytevc1', 'hvc1', 'hev1'])
export const vvcCodecs = new Set(['bytevc2', 'vvc', 'h266', 'vvc1', 'vvi1'])

export function formatCodecLabel(codec?: string | null, isH265 = false, compact = false) {
  const normalized = codec?.trim().toLowerCase()
  if (normalized && vvcCodecs.has(normalized)) return compact ? 'VVC' : 'ByteVC2 (VVC / H.266)'
  if (isH265 || (normalized && hevcCodecs.has(normalized))) return compact ? 'HEVC' : 'HEVC (H.265)'
  return normalized === 'h264' || normalized === 'avc' || normalized === 'avc1' ? 'H.264' : codec?.toUpperCase()
}

export const codecLabels = { h264: 'H.264', hevc: 'HEVC (H.265)', other: '其他视频编码' }

export const storageHealthLabels: Record<StorageHealth, string> = {
  online: '正常', read_only: '媒体库为只读', offline: '不可访问',
}

export const storageHealthCodeLabels: Record<string, string> = {
  STORAGE_OFFLINE: '媒体库不可访问，请检查硬盘连接与挂载。',
  STORAGE_READ_ONLY: '请检查挂载选项和目录写入权限。',
  STORAGE_VOLUME_DETACHED: '媒体库挂载已断开或卷已更换，请重新连接原存储卷。',
  STORAGE_IDENTITY_MISMATCH: '目录的媒体库标识不匹配，请确认连接的是正确的存储卷。',
  STORAGE_CROSS_DEVICE_LAYOUT: '媒体库的归档目录与临时目录必须位于同一文件系统。',
  STORAGE_RECOVERED: '媒体库存储已恢复。',
}

export const migrationStatusLabels: Record<StorageMigrationStatus, string> = {
  running: '迁移中', switching: '正在切换路径', succeeded: '已完成',
  failed: '失败', canceled: '已取消', interrupted: '已中断',
}

export const migrationStageLabels: Record<string, string> = {
  preparing: '预检', scanning: '盘点文件', copying: '复制与校验', switching: '切换路径', cleaning: '清理旧文件',
}

export const cleanupStatusLabels: Record<StorageCleanupStatus, string> = {
  not_requested: '无需清理', pending: '待清理', running: '清理中',
  succeeded: '已清理', partial: '部分清理', failed: '清理失败', interrupted: '清理中断',
}

export const storageFailureCodeLabels: Record<string, string> = {
  ...storageHealthCodeLabels,
  STORAGE_BUSY: '媒体库有任务正在运行，请等同步、下载或导入结束后重试。',
  STORAGE_CLEANUP_ACTIVE_SOURCE: '旧目录路径确认有误，或该目录仍是当前媒体库。',
  STORAGE_CLEANUP_BUSY: '旧目录仍在读取，请稍后重试清理。',
  STORAGE_CLEANUP_SUPERSEDED: '当前媒体库已变更，无法从这条记录清理旧目录。',
  STORAGE_CLEANUP_FAILED: '旧目录清理失败，请查看清理结果。',
  STORAGE_CLEANUP_PARTIAL: '旧目录仅部分清理，请查看保留的文件。',
  STORAGE_CLEANUP_INTERRUPTED: '旧目录清理已中断。',
  STORAGE_CLEANUP_SUCCEEDED: '旧目录清理已完成。',
  STORAGE_CONFIRMATION_REQUIRED: '目标目录已有文件或归档不匹配，请检查结果并确认后重试。',
  STORAGE_IMPORT_STAGING_ACTIVE: '有上传批次仍在暂存，请先处理这些批次。',
  STORAGE_MANIFEST_INVALID: '迁移清单缺失或无法通过校验，无法清理旧目录。',
  STORAGE_MIGRATION_ACTIVE: '当前有存储操作正在进行，请完成后重试。',
  STORAGE_MIGRATION_CANCELED: '媒体库迁移已取消。',
  STORAGE_MIGRATION_FAILED: '媒体库迁移失败，请查看迁移记录。',
  STORAGE_MIGRATION_INTERRUPTED: '媒体库迁移已中断，请查看迁移记录。',
  STORAGE_MIGRATION_SUCCEEDED: '媒体库路径已切换。',
  STORAGE_MIGRATION_SWITCHING: '正在切换媒体库路径，此阶段无法取消。',
  STORAGE_PATH_CONFLICT: '目标路径与当前媒体库或其他受保护的目录重叠。',
  STORAGE_PATH_INVALID: '存储路径无效，请填写容器内的绝对目录路径。',
  STORAGE_PATH_NOT_ALLOWED: '路径不在允许的挂载范围内。',
  STORAGE_PATH_SAME_AS_CURRENT: '该路径已是当前媒体库位置。',
  STORAGE_PROBE_UNAVAILABLE: '无法检测存储，请检查挂载后重试。',
  STORAGE_SOURCE_NOT_ONLINE: '源媒体库不可用，请恢复源存储后重试。',
  STORAGE_SWITCH_FAILED: '媒体库路径切换失败，请检测目标路径后重试。',
  STORAGE_TARGET_FILE_TOO_LARGE: '有归档文件超过目标文件系统的单文件大小限制。',
  STORAGE_TARGET_NOT_WRITABLE: '目标目录不可写，请检查挂载与目录权限。',
  DISK_SPACE_LOW: '磁盘可用空间低于预留阈值，请检查存储设置。',
  FAT32_FILE_SIZE_LIMIT: 'FAT32 限制单文件大小，请检查归档文件大小。',
  NETWORK_FILESYSTEM: '网络文件系统可能影响播放和迁移速度。',
  COPY_FAILED: '无法复制归档文件。',
  SOURCE_FILE_CHANGED: '读取时源文件发生了变化。',
  SOURCE_FILE_MISSING: '缺少预期的源文件。',
  SOURCE_CHECKSUM_MISMATCH: '源文件校验失败。',
  TARGET_FILE_CONFLICT: '目标目录已有同名但内容不同的文件。',
  READBACK_CHECKSUM_MISMATCH: '目标文件回读校验失败。',
  UNSAFE_SOURCE_ENTRY: '源媒体库中存在无法安全读取的路径。',
  SOURCE_CLEANUP_NOT_AVAILABLE: '此迁移记录没有可清理的旧目录。',
  CLEANUP_FAILED: '无法清理旧目录中的该文件。',
  CLEANUP_FILE_CHANGED: '新目录中的文件缺失或内容不同，已保留源文件。',
  STARTUP_RECOVERY: '服务重启时发现未完成的存储操作。',
  USER_CANCELED: '迁移已取消。',
}

const errorLabels: Record<string, string> = {
  CREATOR_UNASSIGNED: '请为此作品指定博主。',
  AMBIGUOUS_CREATOR_NICKNAME: '识别出多个同名博主，请指定归属。',
  CREATOR_DIR_SIDECAR_MISMATCH: '目录名称与元数据中的作者不同。',
  CREATOR_REDIRECTED_AFTER_MERGE: '原博主已合并，作品将归入合并目标。',
  TARGET_CREATOR_UNAVAILABLE: '所选博主已不可用，请重新指定。',
  TARGET_CREATOR_UNSUBSCRIBED: '所选博主已移出订阅，仍可归档本地作品。',
  STRIPPED_UPLOAD_ROOT_DIR: '已忽略上传目录的最外层。',
  CREATOR_UNSUPPORTED: '当前采集器不支持同步博主作品。',
  CREATOR_UNAVAILABLE: '博主主页当前不可访问，已归档作品会保留。',
  INCOMPLETE_POST_PAGE: '抖音返回的博主作品页不完整，请稍后重试。',
  ANOMALOUS_EMPTY_SYNC: '抖音返回空的博主作品列表，本次未更新回填状态。',
  ANOMALOUS_TRUNCATED_DEEP_SYNC: '抖音返回的作品数异常偏少，本次未标记作品失效。',
  IMPORT_DUPLICATE_WORK_UNAVAILABLE: '重复作品已不可用，无法将其关联到博主。',
  INVALID_CREATOR_URL: '未识别到有效的抖音主页，请粘贴完整主页链接、分享口令或 sec_uid。',
  FOLLOWING_LIST_PRIVATE: '该账号的关注列表不可见。可以改用粘贴主页链接。',
  ACCOUNT_IDENTITY_MISSING: '尚未识别该账号的抖音身份，请检查登录态或补充 sec_uid。',
  INVALID_CURSOR: '关注列表分页已过期，请重新加载关注列表。',
  CREATOR_NOT_FOUND: '抖音主页不可访问或已移除。',
  CREATOR_ALREADY_MERGED: '此博主已合并。',
  CREATOR_NOT_ACTIVE: '请先重新订阅该博主。',
  CREATOR_LOCAL_ONLY: '请先绑定抖音主页。',
  CREATOR_ALREADY_BOUND: '该博主已绑定抖音主页。',
  CONFLICT_CREATOR_DUPLICATE: '此账号下已有相同的博主。',
  IMPORT_BATCH_ACTIVE: '该账号有博主导入批次进行中，请等待导入结束。',
  INVALID_URL: '未识别到有效的抖音作品链接。请粘贴完整分享口令或作品链接。',
  SSRF_BLOCKED: '链接或跳转目标超出了服务端允许的抖音公网域名范围。',
  ACCOUNT_UNCONFIGURED: '请先导入抖音账号 Cookie。',
  ACCOUNT_SESSION_EXPIRED: '抖音登录态已过期，请更新 Cookie 后重试。',
  ACCOUNT_VERIFICATION_REQUIRED: '同步已暂停。请在抖音官方页面完成人工验证，再回到账号设置恢复。',
  ACCOUNT_PAUSED: '账号已手动暂停，请先验证并恢复。',
  ACCOUNT_ARCHIVED: '账号已归档 · 只读。请在账号设置中恢复账号后重试。',
  ACCOUNT_HAS_DATA: '账号仍有关联记录，无法彻底删除。',
  ACCOUNT_ERROR: '账号状态异常，请探测登录态或重新导入 Cookie。',
  CONFLICT_ACCOUNT_DUPLICATE: '该账号已存在，请刷新账号设置或核对 sec_uid。',
  CONFLICT_JOB_RUNNING: '已有列表同步排队或运行，请等待该任务结束。',
  UPSTREAM_RATE_LIMITED: '抖音接口当前限制请求频率，请稍后重试。',
  INTERACTION_UPSTREAM_SYNC_DISABLED: '「将点赞/收藏同步到抖音」已在设置中关闭，仅支持本地保存或从抖音拉取。',
  ...storageFailureCodeLabels,
  STARTUP_RECOVERY: '上次服务退出时任务尚未完成，重启后已标记为失败。',
  DIRECTORY_IMPORT_DISABLED: '服务器导入目录未启用，请检查只读挂载或改用上传。',
  DIRECTORY_UNAVAILABLE: '无法读取该目录，请检查挂载、权限和相对路径。',
  INVALID_SOURCE_PATH: '请输入导入根目录下的相对路径。',
  IMPORT_BATCH_STATE: '批次状态已变化，请刷新后重试。',
  IMPORT_UPLOAD_BUSY: '同时暂存的上传批次已达上限。',
  IMPORT_SCAN_BUSY: '已有扫描正在进行，请等待其结束。',
  IMPORT_COMMIT_BUSY: '已有导入正在执行，请等待其结束。',
  IMPORT_UPLOAD_LIMIT: '文件数、文件体积或暂存空间已达到上传上限。',
  IMPORT_EMPTY_UPLOAD: '请先上传至少一个文件。',
  INVALID_MULTIPART: '上传请求无效，请检查文件名和目录路径后重试。',
  DUPLICATE_RELATIVE_PATH: '已有文件使用相同的相对路径。',
  INVALID_IMPORT_OVERRIDE: '修正值无效，请检查作品 ID、时间和话题格式。',
  IMPORT_ITEM_NOT_SELECTABLE: '请先处理此候选项的异常。',
  IMPORT_NO_SELECTION: '请至少勾选一个候选作品。',
  IMPORT_CANCELED: '批次已取消。',
  IMPORT_EXPIRED: '批次已过期，请重新选择来源。',
  IMPORT_INTERRUPTED: '服务重启中断了该批次。',
  IMPORT_SCAN_FAILED: '扫描失败，请检查来源后重试。',
  IMPORT_COMMIT_FAILED: '导入未能完成，请查看批次明细。',
  IMPORT_FAILED: '批次未能完成，请查看导入记录。',
  IMPORT_ITEM_FAILED: '此候选作品未能完成导入。',
  IMPORT_ITEMS_FAILED: '有候选作品导入失败，请查看结果明细。',
  IMPORT_MATCH_CHANGED: '作品的匹配情况已变化，请重新预检。',
  SOURCE_FILE_CHANGED: '来源文件在预检后发生变化，请重新识别。',
  NO_PRIMARY_MEDIA: '未找到可用的主媒体。',
  NO_MEDIA_FILES: '仅识别到元数据。',
  UNSUPPORTED_MEDIA_FORMAT: '文件的媒体格式不受支持。',
  UNSUPPORTED_OPERATION: '本地作品无法从抖音刷新。',
  SIDECAR_TOO_LARGE: '元数据文件超过大小限制。',
  UNSUPPORTED_TEXT_ENCODING: '元数据文件的文本编码不受支持。',
  UNSAFE_NFO_XML: 'NFO 文件包含不支持的实体或 DTD 声明。',
  NFO_XML_LIMIT: 'NFO 文件超过解析深度或节点数限制。',
  ARCHIVE_FILE_CONFLICT: '已有归档文件的内容与来源文件不同。',
  CONFLICTING_AWEME_IDS: '来源包含多个互相冲突的作品 ID。',
  DUPLICATE_AWEME_ID_IN_BATCH: '批次内有多个候选使用同一个作品 ID。',
  DUPLICATE_IN_BATCH: '批次内已有相同作品。',
  ALREADY_ARCHIVED: '同一作品已归档。',
  MATCHED_BY_CONTENT_SHA256: '按媒体内容匹配到已有作品。',
  MISSING_ARCHIVE_DATA: '已有作品含可补全的资产或字段。',
  LOCAL_ID_CONTENT_MISMATCH: '本地生成的 ID 与已有作品的媒体内容不一致。',
  WORK_TYPE_MISMATCH: '识别出的作品类型与已有归档不同。',
  ASSET_DOWNLOADING: '已有资产正在下载。',
  SCAN_TIMEOUT: '扫描已达到时间上限。',
  INVALID_SIDECAR: '无法读取配对的元数据文件。',
  BATCH_INDEX_LIMIT: '批量元数据索引超过识别上限。',
  NON_DOUYIN_EXTRACTOR: '此 yt-dlp 元数据来自其他平台。',
  MULTIPLE_PRIMARY_VIDEOS: '识别到多个候选主视频。',
  MULTIPLE_VIDEO_PRIMARY: '识别到多个候选主视频。',
  MULTIPLE_AUDIO_BGM: '识别到多个候选背景音乐文件。',
  MULTIPLE_AUTHOR_AVATAR: '识别到多个候选作者头像。',
  MULTIPLE_COVER_THUMB: '识别到多个候选列表缩略图。',
  MULTIPLE_COVER_ORIGIN: '识别到多个候选原始封面。',
  DUPLICATE_LIVE_VIDEO: '检测到重复的实况片段。',
  UNPAIRED_LIVE_VIDEO: '实况片段无法配对到图片。',
  CROSS_DEVICE_SKIPPED: '已跳过位于其他文件系统的来源。',
  HARDLINK_SKIPPED: '已跳过有多个硬链接的文件。',
  SPECIAL_FILE_SKIPPED: '已跳过非常规文件。',
  UNREADABLE_SOURCE_SKIPPED: '已跳过无读取权限的目录或文件。容器以非 root 用户运行，请检查宿主机文件权限以及容器的 PUID/PGID 设置。',
  MEDIA_PROBE_FAILED: '无法读取媒体技术参数。',
  COVER_GENERATION_FAILED: '无法生成封面。',
  THUMBNAIL_GENERATION_FAILED: '无法生成列表缩略图。',
  MAX_ENTRIES: '扫描条目数已达到上限。',
  MAX_DEPTH: '扫描目录层级已达到上限。',
  MAX_FILES: '扫描文件数已达到上限。',
  USER_CANCELED: '任务已按请求取消。',
  CURSOR_LOOP_DETECTED: '分页游标重复或达到安全上限，任务已终止并跳过对账。',
  ANOMALOUS_EMPTY_DEEP_SYNC: '检测到异常空列表，本次跳过该维度的失效对账。',
  CHANNEL_CONFIG_CORRUPT: '无法读取已保存的推送配置。请编辑通道，重新填写必填地址和密钥等信息，再保存以覆盖修复。',
  NOTIFICATION_CHANNEL_LIMIT_REACHED: '推送通道数量已达上限，请删除一个通道后再添加。',
}

export const errorText = (code: string, fallback: string) => errorLabels[code] ?? fallback

const blockedNotificationTarget = '推送地址被服务端的出站安全策略拦截，请检查通道的公网 HTTPS 地址。'
const notificationErrorLabels: Record<string, string> = {
  SSRF_BLOCKED: blockedNotificationTarget,
  NOTIFICATION_SSRF_BLOCKED: blockedNotificationTarget,
  NOTIFICATION_TIMEOUT: '推送请求超时，请稍后重试。',
  NOTIFICATION_CONNECT_ERROR: '无法连接推送服务，请检查服务地址与网络连接。',
  NOTIFICATION_TLS_ERROR: '无法建立安全连接，请检查推送服务的 HTTPS 证书。',
  NOTIFICATION_REDIRECT_BLOCKED: '推送服务返回了重定向，请填写最终的 HTTPS 地址。',
  NOTIFICATION_HTTP_ERROR: '推送服务返回 HTTP 错误，请检查服务地址和通道配置。',
  NOTIFICATION_PROVIDER_ERROR: '推送服务拒绝了消息，请检查通道凭据和目标权限。',
  NOTIFICATION_CONFIG_ERROR: '推送通道配置无效，请检查地址、密钥和其他必填项。',
  NOTIFICATION_TEST_RATE_LIMITED: '测试过于频繁，请等待至少 5 秒后再试。',
  VALIDATION_ERROR: '推送通道配置无效，请检查地址、密钥和其他必填项。',
}

export function notificationErrorText(code: string | null | undefined, fallback: string) {
  return code ? notificationErrorLabels[code] ?? errorText(code, fallback) : fallback
}

export const activeJob = (status: JobStatus) => status === 'queued' || status === 'running'
export type Tone = 'ok' | 'warn' | 'danger' | 'progress' | 'neutral' | 'preserved'
export function statusTone(status: string): Tone {
  if (['active', 'archived', 'ready', 'succeeded', 'imported', 'merged', 'new'].includes(status)) return 'ok'
  if (['verification_required', 'paused_verification', 'failed', 'error', 'conflict'].includes(status)) return 'danger'
  if (['session_expired', 'paused_auth', 'partial', 'partial_succeeded', 'url_expired', 'warning'].includes(status)) return 'warn'
  if (status === 'running' || status === 'downloading' || status === 'scanning' || status === 'uploading') return 'progress'
  return 'neutral'
}

export const enumCookieFormats = {
  auto: '自动识别',
  header: 'Cookie Header',
  cookie_editor_json: 'Cookie-Editor JSON',
  storage_state_json: 'Playwright storageState JSON',
  netscape_txt: 'Netscape cookies.txt',
}

export const importModeLabels: Record<ImportMode, string> = { upload: '上传文件', directory: '扫描目录' }
export const importBatchLabels: Record<ImportBatchStatus, string> = {
  uploading: '上传中', scanning: '识别中', preview_ready: '待确认', queued: '排队中', running: '导入中',
  succeeded: '已完成', partial_succeeded: '部分成功', failed: '失败', canceled: '已取消', expired: '已过期',
}
export const importFormatLabels: Record<ImportFormat, string> = {
  dy_vault: 'ReDou 归档', douyin_raw: '抖音原始 JSON', ytdlp_info: 'yt-dlp 元数据', flat_json: '通用 JSON',
  nfo_xml: 'NFO 元数据', sidecar_txt: '文本元数据', pure_media: '纯媒体', unknown: '未知格式',
}
export const importMatchLabels: Record<ImportMatchStatus, string> = {
  new: '新建', merge_missing: '合并补全', duplicate_skip: '重复跳过', conflict: '冲突', error: '异常',
}
export const importCommitLabels: Record<ImportCommitStatus, string> = {
  pending: '未执行', running: '处理中', imported: '新建成功', merged: '已补全', skipped: '已跳过', failed: '失败', canceled: '已取消',
}
export const importIdSourceLabels: Record<string, string> = {
  ...importFormatLabels, filename: '文件名', content_sha256: '媒体内容哈希', override: '手动修正',
}
export const importStageLabels: Record<string, string> = {
  uploading: '接收文件', scanning: '读取来源目录', grouping: '识别并配对文件', planning: '比对现有归档',
  queued: '等待导入', importing: '写入归档',
}
export const importWorking = (status: ImportBatchStatus) =>
  status === 'uploading' || status === 'scanning' || status === 'queued' || status === 'running'
export const importFinished = (status: ImportBatchStatus) => !importWorking(status) && status !== 'preview_ready'

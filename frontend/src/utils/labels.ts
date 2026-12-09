import type {
  AccountStatus, ArchiveStatus, AssetRole, AssetStatus, Availability, DownloadStatus, EventCategory,
  EventLevel, JobScope, JobStatus, Sort, Source, WorkType,
} from '../api/types'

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
  single_collection: '单个收藏夹', manual_url: '单链归档', retry_downloads: '失败重试',
}
export const sourceLabels: Record<Source, string> = { like: '点赞', bookmark: '默认收藏', manual_url: '手动入库' }
export const modeLabels = { incremental: '增量', deep: '深扫', single: '单次' }
export const triggerLabels = { scheduled: '定时', manual: '手动', startup_recovery: '启动恢复' }
export const downloadLabels: Record<DownloadStatus, string> = {
  queued: '排队中', running: '下载中', succeeded: '已完成', failed: '失败', url_expired: '链接已过期', canceled: '已取消',
}
export const levelLabels: Record<EventLevel, string> = { info: '信息', warning: '警告', error: '错误' }
export const categoryLabels: Record<EventCategory, string> = {
  auth: '登录态', verification: '安全验证', sync: '同步', download: '下载', availability: '失效变更', system: '系统',
}
export const sortLabels: Record<Sort, string> = {
  first_seen_desc: '最近发现', published_desc: '最新发布', published_asc: '最早发布',
  disappeared_desc: '最近失效', size_desc: '体积最大', source_order: '源列表顺序',
}
export const codecLabels = { h264: 'H.264', hevc: 'HEVC (H.265)', other: '其他视频编码' }

const errorLabels: Record<string, string> = {
  INVALID_URL: '未识别到有效的抖音作品链接。请粘贴完整分享口令或作品链接。',
  SSRF_BLOCKED: '链接或跳转目标超出了服务端允许的抖音公网域名范围。',
  ACCOUNT_UNCONFIGURED: '请先导入抖音账号 Cookie。',
  ACCOUNT_SESSION_EXPIRED: '抖音登录态已过期，请更新 Cookie 后重试。',
  ACCOUNT_VERIFICATION_REQUIRED: '同步已暂停。请在抖音官方页面完成人工验证，再回到账号设置恢复。',
  ACCOUNT_PAUSED: '账号已手动暂停，请先验证并恢复。',
  ACCOUNT_ERROR: '账号状态异常，请探测登录态或重新导入 Cookie。',
  CONFLICT_ACCOUNT_DUPLICATE: '该账号已存在，请刷新账号设置或核对 sec_uid。',
  CONFLICT_JOB_RUNNING: '已有列表同步排队或运行，请等待该任务结束。',
  UPSTREAM_RATE_LIMITED: '抖音接口当前限制请求频率，请稍后重试。',
  DISK_SPACE_LOW: '磁盘可用空间低于预留阈值，请检查存储设置。',
  STARTUP_RECOVERY: '上次服务退出时任务尚未完成，重启后已标记为失败。',
  USER_CANCELED: '任务已按请求取消。',
  CURSOR_LOOP_DETECTED: '分页游标重复或达到安全上限，任务已终止并跳过对账。',
  ANOMALOUS_EMPTY_DEEP_SYNC: '检测到异常空列表，本次跳过该维度的失效对账。',
}

export const errorText = (code: string, fallback: string) => errorLabels[code] ?? fallback
export const activeJob = (status: JobStatus) => status === 'queued' || status === 'running'
export type Tone = 'ok' | 'warn' | 'danger' | 'progress' | 'neutral' | 'preserved'
export function statusTone(status: string): Tone {
  if (['active', 'archived', 'ready', 'succeeded'].includes(status)) return 'ok'
  if (['verification_required', 'paused_verification', 'failed', 'error'].includes(status)) return 'danger'
  if (['session_expired', 'paused_auth', 'partial', 'partial_succeeded', 'url_expired', 'warning'].includes(status)) return 'warn'
  if (status === 'running' || status === 'downloading') return 'progress'
  return 'neutral'
}

export const enumCookieFormats = {
  auto: '自动识别',
  header: 'Cookie Header',
  cookie_editor_json: 'Cookie-Editor JSON',
  storage_state_json: 'Playwright storageState JSON',
  netscape_txt: 'Netscape cookies.txt',
}

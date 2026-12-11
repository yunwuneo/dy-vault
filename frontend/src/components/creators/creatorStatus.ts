import { Archive, FolderUp, PauseCircle, ShieldCheck } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { AccountView, CreatorView, JobView } from '../../api/types'
import { accountLabels, errorText } from '../../utils/labels'
import type { Tone } from '../../utils/labels'
import { ApiError } from '../../api/client'
import { invalidate } from '../../stores/updates'

export const creatorHref = (id: number) => `/creators/${id}`
export const creatorImportHref = (creator: CreatorView) =>
  `/import?target=creator&account_id=${creator.account_id}&classify=single&creator_id=${creator.id}`
export const creatorAccount = (creator: CreatorView) => ({
  id: creator.account_id, label: creator.account_label, nickname: creator.account_nickname, archived_at: creator.account_archived_at,
})
export const creatorLastSync = (creator: CreatorView) =>
  [creator.last_incremental_at, creator.last_deep_sync_at].filter(Boolean).sort().at(-1)
export const creatorUnavailable = (creator: CreatorView) =>
  creator.is_private || ['private', 'banned', 'not_found'].includes(creator.upstream_status)

export function creatorJob(creator: CreatorView, jobs: JobView[]) {
  return jobs.find((job) => job.account_id === creator.account_id &&
    (job.scope === 'single_creator' && job.target_ref === String(creator.id)
      || job.current_stage === `creator:${creator.id}`))
}

export function creatorStatus(creator: CreatorView, job?: JobView): {
  label: string; tone: Tone; icon?: LucideIcon; className?: string; dot?: boolean
} {
  if (creator.state === 'merged') return { label: '已合并', tone: 'neutral' }
  if (job?.status === 'queued') return { label: '同步排队中', tone: 'progress', dot: true }
  if (job) return { label: '同步中', tone: 'progress', dot: true, className: 'creator-pill-syncing' }
  if (creatorUnavailable(creator)) return { label: '主页失效·已留存', tone: 'preserved', icon: ShieldCheck }
  if (creator.state === 'unsubscribed') return {
    label: creator.kind === 'local' ? '本地已归档' : '已移出订阅', tone: 'neutral', icon: Archive, className: 'creator-pill-removed',
  }
  if (creator.account_archived_at) return { label: '账号已归档', tone: 'neutral', icon: Archive }
  if (creator.kind === 'local') return { label: '本地导入', tone: 'neutral', icon: FolderUp }
  if (!creator.sync_enabled) return { label: '已暂停', tone: 'neutral', icon: PauseCircle }
  return { label: '在线同步', tone: 'ok', dot: true }
}

export function creatorAccountIssue(account?: AccountView) {
  if (!account) return '请选择账号。'
  if (account.is_archived) return '账号已归档 · 只读。'
  if (account.auth_status !== 'active') return `账号${accountLabels[account.auth_status]}，请前往设置处理。`
  if (Date.parse(account.cooldown_until ?? '') > Date.now()) return '账号正在冷却，请稍后重试。'
}

export const followingStopped = (error: unknown) => error instanceof ApiError &&
  ['ACCOUNT_SESSION_EXPIRED', 'ACCOUNT_VERIFICATION_REQUIRED', 'FOLLOWING_LIST_PRIVATE', 'ACCOUNT_IDENTITY_MISSING'].includes(error.code)

export function creatorError(error: unknown) {
  return error instanceof ApiError ? errorText(error.code, '博主操作失败，请检查账号或稍后重试。') : '博主操作失败，请稍后重试。'
}

export const refreshCreators = () => invalidate('creators', 'accounts', 'stats', 'library', 'jobs', 'work-creators')

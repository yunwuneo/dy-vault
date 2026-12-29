import type {
  AccountView,
  InteractionSyncStatus,
  WorkDetail,
  WorkInteractionResult,
  WorkInteractionView,
  WorkSummary,
} from '../api/types'
import { accountLabel } from './accounts'
import { errorText } from './labels'

export const interactionSyncLabels: Record<InteractionSyncStatus, string> = {
  synced: '已同步至抖音',
  local_only: '仅本地保存',
  pending_sync: '同步中',
  sync_failed: '同步失败 · 已存本地',
  upstream_unavailable: '原视频已失效 · 本地为准',
}

function pickStatus(
  items: WorkInteractionView[],
  field: 'liked' | 'bookmarked'
): InteractionSyncStatus | null {
  if (!items.length) return null
  const key = field === 'liked' ? 'liked_sync_status' : 'bookmarked_sync_status'
  const active = items.filter((item) => item[field]).map((item) => item[key])
  const pool = active.length ? active : items.map((item) => item[key])
  for (const priority of ['sync_failed', 'pending_sync', 'synced', 'upstream_unavailable', 'local_only'] as const) {
    if (pool.includes(priority)) return priority
  }
  return pool[0] ?? null
}

export function resolveInteractionState(
  work: Pick<WorkSummary, 'liked' | 'bookmarked' | 'liked_sync_status' | 'bookmarked_sync_status' | 'interactions' | 'digg_count' | 'collect_count'>,
  detail?: Pick<WorkDetail, 'liked' | 'bookmarked' | 'liked_sync_status' | 'bookmarked_sync_status' | 'interactions' | 'digg_count' | 'collect_count' | 'statistics'>,
  accountId?: number
) {
  const source = detail ?? work
  const all = source.interactions ?? []
  const scoped = accountId !== undefined ? all.filter((item) => item.account_id === accountId) : all
  const liked = accountId !== undefined
    ? scoped.some((item) => item.liked)
    : all.length > 0 ? all.some((item) => item.liked) : Boolean(source.liked)
  const bookmarked = accountId !== undefined
    ? scoped.some((item) => item.bookmarked)
    : all.length > 0 ? all.some((item) => item.bookmarked) : Boolean(source.bookmarked)
  const likedSyncStatus = accountId !== undefined
    ? pickStatus(scoped, 'liked')
    : all.length > 0 ? pickStatus(all, 'liked') : source.liked_sync_status
  const bookmarkedSyncStatus = accountId !== undefined
    ? pickStatus(scoped, 'bookmarked')
    : all.length > 0 ? pickStatus(all, 'bookmarked') : source.bookmarked_sync_status
  const diggCount = detail?.statistics?.digg ?? source.digg_count
  const collectCount = detail?.statistics?.collect ?? source.collect_count
  return {
    liked,
    bookmarked,
    likedSyncStatus,
    bookmarkedSyncStatus,
    diggCount,
    collectCount,
    interactions: all,
  }
}

export function applyOptimisticInteraction<T extends WorkSummary>(
  work: T,
  action: 'like' | 'bookmark',
  nextValue: boolean,
  accountId?: number
): T {
  const current = resolveInteractionState(work, 'statistics' in work ? (work as unknown as WorkDetail) : undefined, accountId)
  const prevValue = action === 'like' ? current.liked : current.bookmarked
  const delta = nextValue === prevValue ? 0 : (nextValue ? 1 : -1)
  const nextDigg = action === 'like' && current.diggCount != null ? Math.max(0, current.diggCount + delta) : current.diggCount
  const nextCollect = action === 'bookmark' && current.collectCount != null ? Math.max(0, current.collectCount + delta) : current.collectCount

  const existing = [...(work.interactions ?? [])]
  const patchEntry = (entry: WorkInteractionView): WorkInteractionView => ({
    ...entry,
    liked: action === 'like' ? nextValue : entry.liked,
    bookmarked: action === 'bookmark' ? nextValue : entry.bookmarked,
    liked_sync_status: action === 'like' ? 'pending_sync' : entry.liked_sync_status,
    bookmarked_sync_status: action === 'bookmark' ? 'pending_sync' : entry.bookmarked_sync_status,
  })
  const makeSynthetic = (targetAccountId: number | null): WorkInteractionView => ({
    account_id: targetAccountId,
    account_label: null,
    account_nickname: null,
    account_archived_at: null,
    liked: action === 'like' ? nextValue : false,
    bookmarked: action === 'bookmark' ? nextValue : false,
    liked_updated_at: null,
    bookmarked_updated_at: null,
    liked_sync_status: action === 'like' ? 'pending_sync' : 'local_only',
    bookmarked_sync_status: action === 'bookmark' ? 'pending_sync' : 'local_only',
    liked_synced_at: null,
    bookmarked_synced_at: null,
    last_sync_error: null,
    updated_at: null,
  })

  if (accountId !== undefined) {
    const idx = existing.findIndex((item) => item.account_id === accountId)
    const target = idx >= 0 ? existing[idx] : undefined
    if (target) existing[idx] = patchEntry(target)
    else existing.push(makeSynthetic(accountId))
  } else if (existing.length === 0) {
    existing.push(makeSynthetic(null))
  } else {
    let idx = 0
    if (action === 'like' && !nextValue) {
      const found = existing.findIndex((item) => item.liked)
      if (found >= 0) idx = found
    } else if (action === 'bookmark' && !nextValue) {
      const found = existing.findIndex((item) => item.bookmarked)
      if (found >= 0) idx = found
    }
    const target = existing[idx]
    if (target) existing[idx] = patchEntry(target)
  }

  const next: T = {
    ...work,
    digg_count: nextDigg,
    collect_count: nextCollect,
    liked: action === 'like' ? nextValue : current.liked,
    bookmarked: action === 'bookmark' ? nextValue : current.bookmarked,
    liked_sync_status: action === 'like' ? 'pending_sync' : current.likedSyncStatus,
    bookmarked_sync_status: action === 'bookmark' ? 'pending_sync' : current.bookmarkedSyncStatus,
    interactions: existing,
  }
  if ('statistics' in next && next.statistics && typeof next.statistics === 'object') {
    return {
      ...next,
      statistics: {
        ...(next as unknown as WorkDetail).statistics,
        digg: nextDigg,
        collect: nextCollect,
      },
    }
  }
  return next
}

export function applyInteractionResult<T extends WorkSummary>(
  work: T,
  result: WorkInteractionResult,
  accountId?: number
): T {
  const interactions = result.interactions
  const scoped = accountId !== undefined
    ? interactions.filter((item) => item.account_id === accountId)
    : interactions
  const next: T = {
    ...work,
    availability: result.availability,
    digg_count: result.digg_count ?? work.digg_count,
    collect_count: result.collect_count ?? work.collect_count,
    liked: scoped.some((item) => item.liked),
    bookmarked: scoped.some((item) => item.bookmarked),
    liked_sync_status: pickStatus(scoped, 'liked'),
    bookmarked_sync_status: pickStatus(scoped, 'bookmarked'),
    interactions,
  }
  if ('statistics' in next && next.statistics && typeof next.statistics === 'object') {
    return {
      ...next,
      statistics: {
        ...(next as unknown as WorkDetail).statistics,
        digg: result.digg_count ?? (next as unknown as WorkDetail).statistics.digg,
        collect: result.collect_count ?? (next as unknown as WorkDetail).statistics.collect,
      },
    }
  }
  return next
}

export function formatInteractionToast(
  action: 'like' | 'bookmark' | 'sync',
  nextValue: boolean | undefined,
  result: WorkInteractionResult,
  accountMap: Map<number, AccountView>,
  showAccountContext: boolean
): { text: string; tone: 'ok' | 'warn' | 'neutral' } {
  const actionLabel =
    action === 'sync'
      ? '同步点赞收藏状态'
      : action === 'like'
        ? (nextValue ? '点赞' : '取消点赞')
        : (nextValue ? '收藏' : '取消收藏')
  const account = result.account_id != null ? accountMap.get(result.account_id) : undefined
  const prefix = showAccountContext && account ? `${accountLabel(account)} · ` : ''
  if (result.sync_outcome === 'synced') {
    return {
      text: action === 'sync' ? `${prefix}已同步抖音点赞与收藏状态` : `${prefix}已${actionLabel}并同步至抖音`,
      tone: 'ok',
    }
  }
  if (result.sync_outcome === 'upstream_unavailable') {
    return {
      text: action === 'sync'
        ? '原视频已在抖音失效，保留本地状态'
        : `原视频已在抖音失效，已在本地${actionLabel}`,
      tone: 'neutral',
    }
  }
  if (result.sync_outcome === 'local_only') {
    return {
      text: action === 'sync' ? '本地作品仅保存在本应用中' : `已在本地${actionLabel}`,
      tone: 'neutral',
    }
  }
  const reason = result.sync_error_code ? errorText(result.sync_error_code, '同步至抖音失败') : '同步至抖音失败'
  return {
    text: `${prefix}已在本地${actionLabel}，但抖音同步失败：${reason}`,
    tone: 'warn',
  }
}

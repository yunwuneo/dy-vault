import { useSyncExternalStore } from 'react'
import { ApiError } from '../../../api/client'
import type {
  StorageMigrationDetailView, StorageMigrationInput, StorageMigrationView, StorageProbeView, StorageStatusView,
} from '../../../api/types'
import { formatNumber } from '../../../utils/format'

export type StorageMode = StorageMigrationDetailView['mode']
export type MigrationOptions = Required<Pick<StorageMigrationInput,
  'source_policy' | 'conflict_policy' | 'verify_readback' | 'allow_missing_source_files'>>

export const defaultMigrationOptions: MigrationOptions = {
  source_policy: 'keep_source',
  conflict_policy: 'abort',
  verify_readback: true,
  allow_missing_source_files: false,
}

export function cleanupNeedsAttention(migration: StorageMigrationView) {
  return ['partial', 'failed', 'interrupted'].includes(migration.cleanup_status)
}

export function storageResultIssue(migration?: StorageMigrationView | null) {
  if (!migration) return
  if (['failed', 'interrupted', 'canceled'].includes(migration.status)) return 'migration'
  if (cleanupNeedsAttention(migration)) return 'cleanup'
}

const resultReadKey = 'dy-vault:storage:read-result'
const resultChanges = new EventTarget()
let fallbackReceipt: string | undefined

function resultReceipt(migration: StorageMigrationView) {
  return `${migration.id}:${migration.updated_at}:${migration.status}:${migration.cleanup_status}`
}

function subscribeResult(callback: () => void) {
  function onStorage(event: StorageEvent) {
    if (event.key === resultReadKey || event.key === null) callback()
  }
  resultChanges.addEventListener('change', callback)
  window.addEventListener('storage', onStorage)
  return () => {
    resultChanges.removeEventListener('change', callback)
    window.removeEventListener('storage', onStorage)
  }
}

export function markStorageResultRead(migration: StorageMigrationView) {
  const receipt = resultReceipt(migration)
  try {
    localStorage.setItem(resultReadKey, receipt)
    fallbackReceipt = undefined
  } catch {
    fallbackReceipt = receipt
  }
  resultChanges.dispatchEvent(new Event('change'))
}

export function useStorageResultRead(migration?: StorageMigrationView | null) {
  return useSyncExternalStore(subscribeResult, () => {
    if (!migration) return false
    const receipt = resultReceipt(migration)
    if (fallbackReceipt === receipt) return true
    try { return localStorage.getItem(resultReadKey) === receipt } catch { return false }
  })
}

export function storageNavStatus(storage: StorageStatusView | null | undefined, resultRead: boolean) {
  if (storage?.health === 'offline') return { tone: 'danger', label: '媒体库不可访问' } as const
  if (storage?.health === 'read_only') return { tone: 'warn', label: '媒体库为只读' } as const
  if (storage?.active_migration) return { tone: 'progress', label: '存储操作进行中' } as const
  const issue = !resultRead && storageResultIssue(storage?.latest_migration)
  if (issue) return { tone: 'warn', label: issue === 'cleanup' ? '旧目录清理未完成' : '迁移未完成' } as const
}

function normalizePath(path: string) {
  return path.replace(/\/{2,}/g, '/').replace(/\/$/, '') || '/'
}

const withinPath = (path: string, parent: string) => parent === '/' || path === parent || path.startsWith(parent + '/')

export function pathIssue(path: string, currentPath: string) {
  if (!path.trim()) return '请输入目标路径。'
  if (!path.startsWith('/')) return '请输入以 / 开头的容器内绝对路径。'
  if (/[\\\p{Cc}\p{Cs}]/u.test(path) || path.split('/').some((part) => part === '.' || part === '..')) {
    return '路径不能包含 .、..、反斜杠或控制字符。'
  }
  const target = normalizePath(path)
  const current = normalizePath(currentPath)
  if (target === current) return '与当前媒体库路径相同。'
  if (withinPath(target, '/data')) return '媒体库不能放在数据库卷 /data 内。'
  if (withinPath(target, current) || withinPath(current, target)) return '目标路径与当前媒体库不能互相嵌套。'
}

export function activeTaskMessage(blockers: StorageStatusView['blockers']) {
  const tasks = [
    [blockers.active_sync_jobs, '同步任务'],
    [blockers.active_download_tasks, '下载任务'],
    [blockers.active_import_batches, '导入批次'],
  ] as const
  const active = tasks.flatMap(([count, label]) => count ? [formatNumber(count) + ' 个' + label] : [])
  return active.length ? '当前有 ' + active.join('、') + '，请等待结束或手动取消后再继续。' : undefined
}

export function probeUsable(probe: StorageProbeView, mode: StorageMode) {
  return probe.valid && Boolean(probe.path) && !probe.read_only_fs
    && (probe.exists ? probe.writable : mode === 'migrate' && probe.creatable)
    && (mode !== 'migrate' || probe.sufficient_space_for_migrate !== false)
}

export function switchImpact(probe: StorageProbeView) {
  const { db_ready_works_count: total, sample_checked_works: checked, sample_matched_works: matched } = probe
  if (total === 0) return { tone: 'neutral', message: '库中暂无已归档作品。', risky: false } as const
  if (!probe.exists || probe.is_empty) {
    return { tone: 'danger', message: `目标目录为空，切换后 ${formatNumber(total)} 个已归档作品的媒体将暂时无法播放。`, risky: true } as const
  }
  if (checked === 0) return { tone: 'warn', message: `未能核对 ${formatNumber(total)} 个已归档作品的媒体。`, risky: true } as const
  const sample = `目标目录匹配 ${formatNumber(matched)} / ${formatNumber(checked)} 个已检查作品`
  if (matched < checked) {
    return { tone: 'warn', message: `${sample}。缺少媒体的作品切换后将暂时无法播放。`, risky: true } as const
  }
  if (checked < total) {
    return { tone: 'warn', message: `${sample}，另有 ${formatNumber(total - checked)} 个已归档作品未经检查。`, risky: true } as const
  }
  return { tone: 'ok', message: `${sample}，已覆盖全部已归档作品。`, risky: false } as const
}

export function storageErrorDetails(error: unknown) {
  const details = error instanceof ApiError ? error.details : undefined
  if (!details || typeof details !== 'object' || Array.isArray(details)) return
  return details
}

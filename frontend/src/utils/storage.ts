import type { Stats, StorageMigrationView, StorageProgressEvent, StorageStatusView } from '../api/types'

export function shortPath(path: string, maxLen = 48) {
  const limit = Math.max(0, Math.floor(maxLen))
  const characters = Array.from(path)
  if (characters.length <= limit) return path
  if (limit <= 1) return '…'.slice(0, limit)

  const segments = path.split('/').filter(Boolean)
  const root = path.startsWith('/') ? '/' : ''
  if (segments.length > 3) {
    const compact = `${root}${segments[0]}/…/${segments.slice(-2).join('/')}`
    if (Array.from(compact).length <= limit) return compact
  }

  const prefix = Math.min(Array.from(root + (segments[0] ?? '')).length, Math.ceil((limit - 1) / 2))
  return `${characters.slice(0, prefix).join('')}…${characters.slice(characters.length - limit + prefix + 1).join('')}`
}

export type WritePausedReason = {
  reason: 'migration' | 'storage_unavailable'
  tone: 'progress' | 'warn' | 'danger'
  title: string
  message: string
}

export function isStorageMigrating(storage?: StorageStatusView | null) {
  const active = storage?.active_migration
  return active?.status === 'running' || active?.status === 'switching'
}

export function isExternalStorage(storage: StorageStatusView) {
  return storage.source === 'database' || storage.configured_path !== storage.default_path
}

export function writePausedReason(storage?: StorageStatusView | null, stats?: Stats | null): WritePausedReason | null {
  const health = storage?.health ?? stats?.storage_status
  if (health === 'offline' || health === 'read_only') {
    const title = health === 'read_only' ? '媒体库为只读' : '媒体库不可访问'
    return { reason: 'storage_unavailable', tone: health === 'read_only' ? 'warn' : 'danger', title, message: `${title}，已暂停` }
  }
  if (isStorageMigrating(storage) || (storage?.active_migration?.cleanup_status !== 'running' && stats?.storage_migration_active)) {
    return { reason: 'migration', tone: 'progress', title: '媒体库迁移中', message: '媒体库迁移中，已暂停' }
  }
  return null
}

export function migrationPercent(migration: StorageMigrationView, live?: StorageProgressEvent | null) {
  if (migration.status === 'succeeded') return 100
  const snapshot = live?.id === migration.id && migration.status === 'running' ? live : migration
  if (snapshot.current_stage === 'preparing' || snapshot.current_stage === 'scanning' || migration.status === 'switching') return null
  const bytes = Math.max(migration.bytes_copied + migration.bytes_skipped, snapshot.bytes_copied + snapshot.bytes_skipped)
  const total = Math.max(migration.bytes_total, snapshot.bytes_total)
  const ratio = total > 0 ? coverageRatio(bytes, total)
    : coverageRatio(snapshot.files_copied + snapshot.files_skipped, snapshot.files_total)
  return ratio === null ? null : Math.floor(ratio * 100)
}

export function etaSeconds(bytesRemaining: number, bytesPerSec?: number | null) {
  if (bytesRemaining <= 0) return 0
  return bytesPerSec != null && Number.isFinite(bytesPerSec) && bytesPerSec > 0
    ? Math.ceil(bytesRemaining / bytesPerSec) : null
}

export function coverageRatio(matched: number, checked: number) {
  return checked > 0 ? Math.max(0, Math.min(1, matched / checked)) : null
}

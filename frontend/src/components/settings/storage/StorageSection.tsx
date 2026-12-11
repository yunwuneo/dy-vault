import { RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView, StorageMigrationView, StorageStatusView } from '../../../api/types'
import { useAction } from '../../../hooks/useAction'
import { useStorageCancellationRequested, useStorageMigrationProgress } from '../../../stores/migrationProgressStore'
import { invalidateSoon, invalidateStorage, onStream } from '../../../stores/updates'
import { formatBytes } from '../../../utils/format'
import { isExternalStorage, migrationPercent } from '../../../utils/storage'
import { useVault } from '../../Layout/VaultProvider'
import { ErrorNotice, Pill } from '../../ui'
import { MigrationHistory } from './MigrationHistory'
import { ResetDefaultDialog } from './ResetDefaultDialog'
import { SourceCleanupBar, SourceCleanupDialog } from './SourceCleanup'
import { StorageMigrationPanel } from './StorageMigrationPanel'
import { StorageOverview } from './StorageOverview'
import { StorageTargetForm } from './StorageTargetForm'
import type { StorageDraft } from './StorageTargetForm'
import { StorageUnavailableNotice } from './StorageUnavailableNotice'
import { cleanupNeedsAttention, markStorageResultRead, storageNavStatus, useStorageResultRead } from './storageState'

const backupKey = (migration: StorageMigrationDetailView) => `backup:${migration.id}:${migration.created_at}`

function storedDismissal(key: string) {
  try { return localStorage.getItem('dy-vault:storage:' + key) === '1' } catch { return false }
}

function StorageStatusPill({ storage, resultRead }: { storage: StorageStatusView; resultRead: boolean }) {
  const active = storage.active_migration
  const live = useStorageMigrationProgress(active?.id)
  const stopping = useStorageCancellationRequested(active)
  const status = storageNavStatus(storage, resultRead)
  if (status?.tone === 'progress' && active) {
    if (stopping) return <Pill tone="warn" dot>正在停止</Pill>
    const percent = migrationPercent(active, live)
    return <Pill tone="progress" dot className="storage-pulsing">
      {active.cleanup_status === 'running' ? '清理旧目录中' : percent === null ? '迁移中' : `迁移中 ${percent}%`}
    </Pill>
  }
  if (status) return <Pill tone={status.tone} dot>{status.label}</Pill>
  return isExternalStorage(storage) ? <Pill tone="ok" dot>外部存储 · 正常</Pill> : <Pill>默认路径</Pill>
}

export function StorageSection() {
  const { storage, settings, notify, writePause } = useVault()
  const [draft, setDraft] = useState<(StorageDraft & { revision: number }) | null>(null)
  const draftRevision = useRef(0)
  const [resetOpen, setResetOpen] = useState(false)
  const [cleanup, setCleanup] = useState<StorageMigrationDetailView>()
  const [hiddenBackups, setHiddenBackups] = useState<string[]>([])
  const [refreshCooldown, setRefreshCooldown] = useState(false)
  const refreshAction = useAction()
  const refreshTimer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const [scrollToMigration, setScrollToMigration] = useState<number>()
  const migrationPanel = useRef<HTMLDivElement>(null)
  const observedCleanup = useRef<{ id: number; startedAt: string | null; notified: boolean }>(undefined)
  const status = storage.data
  const activeMigration = status?.active_migration ?? null
  const latest = status?.latest_migration ?? null
  const resultRead = useStorageResultRead(latest)
  const isActive = Boolean(activeMigration) || writePause?.reason === 'migration'
  const canRefresh = !refreshAction.pending && !refreshCooldown && !storage.loading && storage.data !== null
  const refreshStorage = storage.reload
  const watchingBlockers = Boolean(draft || resetOpen)
  const reserve = settings.data === undefined ? undefined : settings.data.min_free_disk_mb * 1024 * 1024
  const cleaning = activeMigration?.cleanup_status === 'running' ? activeMigration : null
  const result = !activeMigration && !resultRead ? latest : null
  const backup = cleaning ?? (latest && (latest.can_cleanup_source || cleanupNeedsAttention(latest))
    && !hiddenBackups.includes(backupKey(latest)) && !storedDismissal(backupKey(latest)) ? latest : null)
  const migrating = cleaning ? null : activeMigration
  const cleanupBlocked = isActive ? '请等待当前存储操作完成。'
    : !status?.library.available ? '新路径当前不可访问，暂不允许清理旧目录。' : undefined

  useEffect(() => () => clearTimeout(refreshTimer.current), [])
  useEffect(() => {
    if (!watchingBlockers) return
    refreshStorage()
    const timer = setInterval(() => { if (!document.hidden) refreshStorage() }, 4000)
    return () => clearInterval(timer)
  }, [watchingBlockers, refreshStorage])
  useEffect(() => {
    if (scrollToMigration === undefined || (activeMigration?.id !== scrollToMigration && latest?.id !== scrollToMigration)) return
    migrationPanel.current?.scrollIntoView({
      block: 'nearest', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    })
  }, [scrollToMigration, activeMigration?.id, latest?.id])
  const observeCleanup = useCallback((migration: StorageMigrationView | null) => {
    if (!migration) return
    const observed = observedCleanup.current
    const sameAttempt = observed?.id === migration.id && observed.startedAt === migration.cleanup_started_at
    if (migration.cleanup_status === 'running' && !sameAttempt) {
      observedCleanup.current = { id: migration.id, startedAt: migration.cleanup_started_at, notified: false }
    } else if (migration.cleanup_status === 'succeeded' && sameAttempt && !observed.notified) {
      observed.notified = true
      notify(`已清理旧目录，释放 ${formatBytes(migration.cleanup_bytes_freed)}`)
    }
  }, [notify])
  useEffect(() => {
    observeCleanup(activeMigration)
    observeCleanup(latest)
  }, [activeMigration, latest, observeCleanup])
  useEffect(() => onStream('storage.migration.updated', observeCleanup), [observeCleanup])

  function hideBackup(key: string) {
    setHiddenBackups((previous) => [...previous, key])
    try { localStorage.setItem('dy-vault:storage:' + key, '1') } catch { /* Keep the dismissal for this page session. */ }
  }

  function recheck() {
    if (!canRefresh) return
    setRefreshCooldown(true)
    refreshTimer.current = setTimeout(() => setRefreshCooldown(false), 3000)
    void refreshAction.run(async () => {
      const next = await api.reloadStorage()
      storage.mutate(() => next)
      invalidateStorage(true)
    })
  }

  function updateMigration(migration: StorageMigrationDetailView) {
    const active = migration.status === 'running' || migration.status === 'switching' || migration.cleanup_status === 'running'
    storage.mutate((previous) => {
      if (!previous) return previous
      const latest = previous.latest_migration
      const current = previous.active_migration
      const previousRow = current?.id === migration.id ? current : latest?.id === migration.id ? latest : undefined
      if (previousRow && previousRow.updated_at > migration.updated_at) return previous
      return {
        ...previous,
        active_migration: active ? migration : current?.id === migration.id ? null : current,
        latest_migration: !latest || migration.id >= latest.id ? migration : latest,
      }
    })
    invalidateStorage()
    invalidateSoon('storage-migrations')
  }

  function started(migration: StorageMigrationDetailView | null, next?: StorageStatusView) {
    setDraft(null)
    if (next) {
      storage.mutate(() => next)
      invalidateStorage(true)
      invalidateSoon('storage-migrations')
    } else if (migration) updateMigration(migration)
    if (migration) {
      setScrollToMigration(migration.id)
      if (migration.status === 'running') notify(`迁移任务 #${migration.id} 已开始`)
    }
  }

  function openForm(next: StorageDraft) {
    draftRevision.current += 1
    setDraft({ ...next, revision: draftRevision.current })
  }

  function openTarget() {
    openForm({ mode: status?.health === 'offline' ? 'switch_only' : 'migrate', focus: true })
  }

  const selectedCleanup = cleanup && (latest?.id === cleanup.id ? latest : cleanup)
  return <section className="panel stack" id="storage">
    <div className="panel-heading">
      <h2>存储与迁移</h2>
      <div className="row wrap">
        {status && <StorageStatusPill storage={status} resultRead={resultRead} />}
        {status !== null && <button type="button" className="button small icon-button" title="重新检测存储状态" aria-label="重新检测存储状态"
          disabled={!canRefresh} onClick={recheck}>
          <RefreshCw size={15} strokeWidth={1.65} className={refreshAction.pending ? 'storage-spin' : undefined} aria-hidden="true" />
        </button>}
      </div>
    </div>
    <ErrorNotice error={refreshAction.error ?? storage.error} retry={canRefresh ? recheck : undefined} />
    {storage.loading && <div className="storage-overview" role="status" aria-label="正在读取存储状态">
      <div className="skeleton storage-skeleton" /><div className="skeleton storage-skeleton" />
    </div>}
    {status === null && <p className="muted">当前访问方式无权管理存储。</p>}
    {status && <>
      {status.health !== 'online' && <StorageUnavailableNotice storage={status} active={isActive}
        reloadDisabled={!canRefresh} onReload={recheck} onTarget={openTarget} onReset={() => setResetOpen(true)} />}
      <StorageOverview storage={status} reserve={reserve} active={isActive} formOpen={Boolean(draft)}
        onTarget={() => draft ? setDraft(null) : openTarget()}
        onReset={() => setResetOpen(true)} />
      {(migrating || result || backup) && <div ref={migrationPanel} className="storage-migration-anchor stack">
        <StorageMigrationPanel active={migrating} result={result} onChanged={updateMigration}
          onDismiss={markStorageResultRead}
          onRetry={(migration) => openForm({ mode: migration.mode, path: migration.target_path, focus: true, recheck: true })}
          onCleanup={cleanupBlocked || (backup && backup.id === result?.id) ? undefined : setCleanup} />
        {backup && <SourceCleanupBar key={backup.id} migration={backup}
          blocked={cleanupBlocked ?? (backup.can_cleanup_source ? undefined : '当前媒体库位置已变更，暂不允许清理此目录。')}
          onHide={() => hideBackup(backupKey(backup))} onCleanup={() => setCleanup(backup)} onChanged={updateMigration} />}
      </div>}
      {draft && <StorageTargetForm key={draft.revision} storage={status} draft={draft} active={isActive}
        reserve={reserve} onClose={() => setDraft(null)} onStarted={started} onRefresh={refreshStorage} />}
      {latest && <MigrationHistory cleanupBlocked={cleanupBlocked} onCleanup={setCleanup} />}
      {resetOpen && <ResetDefaultDialog storage={status} active={isActive} onClose={() => setResetOpen(false)}
        onReset={({ storage, migration }) => {
          setResetOpen(false)
          started(migration, storage)
          notify('已恢复默认媒体库路径')
        }} onRefresh={refreshStorage} />}
      {selectedCleanup && <SourceCleanupDialog key={selectedCleanup.id} migration={selectedCleanup} blocked={cleanupBlocked}
        onClose={() => setCleanup(undefined)} onChanged={updateMigration} />}
    </>}
  </section>
}

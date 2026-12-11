import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api, ApiError } from '../../api/client'
import { listImportBatches } from '../../api/endpoints'
import type { AccountView, AuthView, JobView } from '../../api/types'
import { useLocation } from 'react-router-dom'
import { accountLabel, isArchived, readAccountScope } from '../../utils/accounts'
import { useEventStream } from '../../hooks/useEventStream'
import { useResource } from '../../hooks/useResource'
import { invalidate, invalidateSoon, onStream } from '../../stores/updates'
import { accountLabels, activeJob, errorText, importWorking } from '../../utils/labels'
import { shortPath, writePausedReason } from '../../utils/storage'

const emptyAccounts: AccountView[] = []
const emptyJobs: JobView[] = []

function useVaultData(authenticated: boolean, onExpired: () => void) {
  const accounts = useResource('accounts', api.accounts, 'accounts')
  const { pathname, search } = useLocation()
  const selectedAccountId = readAccountScope(pathname, search)
  const allAccounts = accounts.data ?? emptyAccounts
  const { nonArchivedAccounts, archivedAccounts, activeAccounts, accountMap } = useMemo(() => {
    const nonArchivedAccounts = allAccounts.filter((account) => !isArchived(account))
    return {
      nonArchivedAccounts,
      archivedAccounts: allAccounts.filter(isArchived),
      activeAccounts: nonArchivedAccounts.filter(({ auth_status }) => auth_status === 'active'),
      accountMap: new Map(allAccounts.map((account) => [account.id, account])),
    }
  }, [allAccounts])
  const selectedAccount = selectedAccountId === undefined ? undefined : accountMap.get(selectedAccountId)
  const isUnknownAccount = Boolean(accounts.data && selectedAccountId !== undefined && !selectedAccount)
  const showAccountContext = allAccounts.length > 1 || archivedAccounts.length > 0 || selectedAccountId !== undefined
  const hasMultipleAccounts = nonArchivedAccounts.length > 1
  const scopeKey = selectedAccountId !== undefined && !selectedAccount ? null : String(selectedAccountId ?? 'all')
  const stats = useResource(scopeKey, (signal) => api.stats(selectedAccountId, signal), 'stats')
  const storage = useResource(authenticated ? 'storage' : null, async (signal) => {
    try {
      return await api.storageStatus(signal)
    } catch (error) {
      if (error instanceof ApiError && error.status === 403) return null
      throw error
    }
  }, 'storage')
  const writePause = writePausedReason(storage.data, stats.data)
  const storageOperationActive = Boolean(storage.data?.active_migration) || stats.data?.storage_migration_active === true
  const refreshStorage = storage.reload
  const refreshStats = stats.reload
  const storageAllowed = storage.data !== null
  useEffect(() => {
    if (!authenticated || !storageOperationActive) return
    const timer = setInterval(() => {
      if (storageAllowed) refreshStorage()
      refreshStats()
    }, 5000)
    return () => clearInterval(timer)
  }, [authenticated, storageOperationActive, refreshStats, refreshStorage, storageAllowed])
  const settings = useResource('settings', api.settings, 'settings')
  const collections = useResource(scopeKey, (signal) => api.collections(selectedAccountId, signal), 'collections')
  const jobs = useResource('active-jobs', async (signal) => {
    const [running, queued] = await Promise.all([
      api.jobs({ status: 'running', page_size: 100 }, signal), api.jobs({ status: 'queued', page_size: 100 }, signal),
    ])
    return [...running.items, ...queued.items]
  }, 'jobs')
  const downloadCount = useResource(scopeKey, async (signal) =>
    (await api.downloads({ account_id: selectedAccountId, status: ['queued', 'running'], page_size: 1 }, signal)).total, 'downloads')
  const importBatches = useResource('recent-import-status', (signal) => listImportBatches({ page_size: 100 }, signal), 'imports')
  const [importUploading, setImportUploading] = useState(false)
  const activeImportStatus = importUploading ? 'uploading'
    : importBatches.data?.items.find(({ status }) => importWorking(status))?.status
      ?? importBatches.data?.items.find(({ status }) => status === 'preview_ready')?.status
  const stream = useEventStream(authenticated, onExpired)
  const [probeUntilById, setProbeUntilById] = useState<Map<number, number>>(() => new Map())
  const [probePendingIds, setProbePendingIds] = useState<ReadonlySet<number>>(() => new Set())
  const pendingProbes = useRef(new Set<number>())
  const [notice, setNotice] = useState<{ text: string; tone: 'ok' | 'warn' | 'danger' | 'neutral' }>()
  const notify = useCallback((text: string, tone: 'ok' | 'warn' | 'danger' | 'neutral' = 'ok') => setNotice({ text, tone }), [])
  useEffect(() => {
    if (!authenticated || !storageAllowed) return
    const controller = new AbortController()
    const seen = new Set<number>()
    const stop = onStream('storage.migration.updated', (migration) => {
      if (migration.status !== 'succeeded' || !migration.switched_at || migration.updated_at !== migration.switched_at
        || (migration.cleanup_status !== 'pending' && migration.cleanup_status !== 'not_requested') || seen.has(migration.id)) return
      seen.add(migration.id)
      void api.storageMigration(migration.id, controller.signal).then(({ target_path }) => {
        if (!controller.signal.aborted) notify(`媒体库已切换到 ${shortPath(target_path)}`)
      }).catch(() => { /* The storage resource still refreshes independently. */ })
    })
    return () => { stop(); controller.abort() }
  }, [authenticated, notify, storageAllowed])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(undefined), 4800)
    return () => clearTimeout(timer)
  }, [notice])
  const { mutate } = jobs
  const updateJob = useCallback((job: JobView) => {
    mutate((items) => {
      const next = items.filter(({ id }) => id !== job.id)
      if (activeJob(job.status)) next.push(job)
      return next
    })
  }, [mutate])
  useEffect(() => onStream('job.updated', updateJob), [updateJob])
  useEffect(() => {
    const refreshCreators = () => {
      for (const topic of ['creators', 'library', 'stats', 'accounts', 'jobs', 'work-creators']) invalidateSoon(topic)
    }
    const stopUpdated = onStream('creator.updated', refreshCreators)
    const stopMerged = onStream('creator.merged', refreshCreators)
    return () => { stopUpdated(); stopMerged() }
  }, [])
  useEffect(() => onStream('event.created', (event) => {
    const id = event.account_id
    if (event.level === 'info' || event.acknowledged_at || (selectedAccountId !== undefined && id !== null && id !== selectedAccountId)) return
    const prefix = selectedAccountId === undefined && allAccounts.length > 1 && id !== null
      ? `${accountLabel(accountMap.get(id) ?? { id, label: event.account_label, nickname: event.account_nickname })} · ` : ''
    notify(prefix + errorText(event.code, event.message), event.level === 'error' ? 'danger' : 'warn')
  }), [accountMap, allAccounts.length, notify, selectedAccountId])
  function updateAccount(view: AccountView) {
    accounts.mutate((items) => {
      const existing = items.some(({ id }) => id === view.id)
      return existing ? items.map((item) => item.id === view.id ? view : item) : [...items, view]
    })
    accounts.reload()
  }
  async function probeAccount(accountId: number) {
    const target = accountMap.get(accountId)
    if (!target?.credentials_updated_at || isArchived(target) || pendingProbes.current.has(accountId)
      || (probeUntilById.get(accountId) ?? 0) > Date.now()) return
    pendingProbes.current.add(accountId)
    setProbePendingIds(new Set(pendingProbes.current))
    const coolDown = () => setProbeUntilById((current) => new Map(current).set(accountId, Date.now() + 10_000))
    try {
      const result = await api.accountAction(accountId, 'check-session')
      updateAccount(result)
      coolDown()
      if (result.cooldown_until && Date.parse(result.cooldown_until) > Date.now()) {
        notify('抖音当前限制请求频率，请在冷却后重试。', 'warn')
      } else if (result.auth_status === 'paused_manual' && !result.auth_status_reason) {
        notify('登录态有效。点击「验证并恢复」可重新启用同步。', 'neutral')
      } else {
        notify(`探测结果 · ${accountLabels[result.auth_status]}`, result.auth_status === 'active' ? 'ok' : 'warn')
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 429) coolDown()
      notify(error instanceof ApiError ? errorText(error.code, error.message) : '探测失败，请稍后重试。', 'warn')
      accounts.reload()
    } finally {
      pendingProbes.current.delete(accountId)
      setProbePendingIds(new Set(pendingProbes.current))
    }
  }
  const runningJobs = jobs.data ?? emptyJobs
  const scopedJobs = runningJobs.filter(({ account_id }) => selectedAccountId === undefined || account_id === selectedAccountId)
  const runningSyncAccounts = new Set(scopedJobs.filter(({ status, scope }) =>
    status === 'running' && scope !== 'manual_url' && scope !== 'retry_downloads').map(({ account_id }) => account_id)).size
  const currentJob = scopedJobs.find((job) => job.status === 'running') ?? scopedJobs[0]
  function listJobForAccount(accountId: number) {
    return runningJobs.find(({ account_id, scope }) => account_id === accountId && scope !== 'manual_url' && scope !== 'retry_downloads')
  }
  return { accounts, allAccounts, nonArchivedAccounts, archivedAccounts, activeAccounts, accountMap, hasMultipleAccounts,
    selectedAccountId, selectedAccount, isUnknownAccount, showAccountContext, runningJobs, runningSyncAccounts, listJobForAccount, currentJob,
    stats, storage, writePause, settings, collections, downloadCount,
    activeImportStatus, stream, importUploading, setImportUploading,
    notice, notify, updateJob, updateAccount, probeAccount, probePendingIds, probeUntilById }
}

type Vault = ReturnType<typeof useVaultData> & { auth: AuthView; version?: string; logout: () => Promise<void> }
const VaultContext = createContext<Vault | null>(null)

export function VaultProvider({ auth, version, onExpired, children }: {
  auth: AuthView; version?: string; onExpired: () => void; children: ReactNode
}) {
  const data = useVaultData(auth.authenticated, onExpired)
  const { notice } = data
  const toast = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = toast.current
    if (!notice || !element) return
    const show = () => {
      try {
        element.hidePopover?.()
        element.showPopover?.()
      } catch { /* The document may no longer be active. */ }
    }
    const onDialogToggle = (event: Event) => {
      if (event.target instanceof HTMLDialogElement && event.target.open) show()
    }
    show()
    document.addEventListener('toggle', onDialogToggle, true)
    return () => {
      document.removeEventListener('toggle', onDialogToggle, true)
      try { element.hidePopover?.() } catch { /* The toast may already be detached. */ }
    }
  }, [notice])
  async function logout() {
    await api.logout()
    onExpired()
  }
  return <VaultContext.Provider value={{ ...data, auth, version, logout }}>
    {children}
    {notice && <div ref={toast} popover="manual" className={`toast notice tone-${notice.tone}`} role="status">{notice.text}</div>}
  </VaultContext.Provider>
}

export function useVault() {
  const vault = useContext(VaultContext)
  if (!vault) throw new Error('Missing VaultProvider')
  return vault
}

export const refreshAfterJob = () => invalidate('jobs', 'downloads')

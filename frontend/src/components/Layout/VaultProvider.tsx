import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api, ApiError } from '../../api/client'
import { listImportBatches } from '../../api/endpoints'
import type { AccountView, AuthView, JobView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useEventStream } from '../../hooks/useEventStream'
import { useResource } from '../../hooks/useResource'
import { invalidate, onStream } from '../../stores/updates'
import { accountLabels, activeJob, errorText, importWorking } from '../../utils/labels'

function useVaultData(onExpired: () => void) {
  const accounts = useResource('accounts', api.accounts, 'accounts')
  const stats = useResource('stats', api.stats, 'stats')
  const settings = useResource('settings', api.settings, 'settings')
  const collections = useResource('collections', api.collections, 'collections')
  const jobs = useResource('active-jobs', async (signal) => {
    const [running, queued] = await Promise.all([
      api.jobs({ status: 'running', page_size: 100 }, signal), api.jobs({ status: 'queued', page_size: 100 }, signal),
    ])
    return [...running.items, ...queued.items]
  }, 'jobs')
  const downloadCount = useResource('active-downloads', async (signal) =>
    (await api.downloads({ status: ['queued', 'running'], page_size: 1 }, signal)).total, 'downloads')
  const importBatches = useResource('recent-import-status', (signal) => listImportBatches({ page_size: 100 }, signal), 'imports')
  const [importUploading, setImportUploading] = useState(false)
  const activeImportStatus = importUploading ? 'uploading'
    : importBatches.data?.items.find(({ status }) => importWorking(status))?.status
      ?? importBatches.data?.items.find(({ status }) => status === 'preview_ready')?.status
  const stream = useEventStream(true, onExpired)
  const [probeUntil, setProbeUntil] = useState(0)
  const probeAction = useAction()
  const [notice, setNotice] = useState<{ text: string; tone: 'ok' | 'warn' | 'danger' | 'neutral' }>()
  const notify = useCallback((text: string, tone: 'ok' | 'warn' | 'danger' | 'neutral' = 'ok') => setNotice({ text, tone }), [])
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
  useEffect(() => onStream('event.created', (event) => {
    if (event.level !== 'info' && !event.acknowledged_at) {
      notify(errorText(event.code, event.message), event.level === 'error' ? 'danger' : 'warn')
    }
  }), [notify])
  const account = accounts.data?.[0]
  function updateAccount(view: AccountView) {
    accounts.mutate((items) => {
      const existing = items.some(({ id }) => id === view.id)
      return existing ? items.map((item) => item.id === view.id ? view : item) : [...items, view]
    })
    accounts.reload()
  }
  const probe = () => probeAction.run(async () => {
    if (!account?.credentials_updated_at) return
    try {
      const result = await api.accountAction(account.id, 'check-session')
      updateAccount(result)
      setProbeUntil(Date.now() + 10_000)
      if (result.cooldown_until && Date.parse(result.cooldown_until) > Date.now()) {
        notify('抖音当前限制请求频率，请在冷却后重试。', 'warn')
      } else if (result.auth_status === 'paused_manual' && !result.auth_status_reason) {
        notify('登录态有效。点击「验证并恢复」可重新启用同步。', 'neutral')
      } else {
        notify(`探测结果 · ${accountLabels[result.auth_status]}`, result.auth_status === 'active' ? 'ok' : 'warn')
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 429) setProbeUntil(Date.now() + 10_000)
      notify(error instanceof ApiError ? errorText(error.code, error.message) : '探测失败，请稍后重试。', 'warn')
      accounts.reload()
    }
  })
  const listJob = jobs.data?.find((job) => !['manual_url', 'retry_downloads'].includes(job.scope))
  const currentJob = jobs.data?.find((job) => job.status === 'running') ?? jobs.data?.[0]
  return { account, accounts, stats, settings, collections, jobs, listJob, currentJob, downloadCount, activeImportStatus, stream,
    importUploading, setImportUploading, notice, notify, updateJob, updateAccount, probe, probePending: probeAction.pending, probeUntil }
}

type Vault = ReturnType<typeof useVaultData> & { auth: AuthView; version?: string; logout: () => Promise<void> }
const VaultContext = createContext<Vault | null>(null)

export function VaultProvider({ auth, version, onExpired, children }: {
  auth: AuthView; version?: string; onExpired: () => void; children: ReactNode
}) {
  const data = useVaultData(onExpired)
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

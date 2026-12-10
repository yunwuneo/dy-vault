import { CirclePlay, RefreshCw, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { AccountView, DownloadStatus, DownloadView, JobInput, JobView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { useTaskProgress } from '../../stores/downloadProgressStore'
import { invalidate, onStream } from '../../stores/updates'
import { formatDuration, formatRate } from '../../utils/format'
import { accountLabels, activeJob, assetLabels, eventCategoryLabels, errorText, jobLabels, levelLabels,
  modeLabels, scopeLabels, statusTone, triggerLabels } from '../../utils/labels'
import { enumParam, positiveId } from '../../utils/safety'
import { accountLabel, accountSettingsLink, pickActiveAccount, withAccountParam } from '../../utils/accounts'
import { AccountBadge } from '../AccountBadge'
import { AccountSelect } from '../AccountSelect'
import { DownloadRetryMeta } from '../DownloadRetryMeta'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { Bytes, Dialog, ErrorNotice, Pagination, Pill, ProgressBar, Time } from '../ui'

type PanelProps = { params: URLSearchParams; change: (values: Record<string, string | undefined>) => void }
type Attributed = { account_id: number | null; account_label: string | null; account_nickname: string | null; account_archived_at: string | null }

function AccountAttribution({ item }: { item: Attributed }) {
  const { accountMap } = useVault()
  const { pathname, search, hash } = useLocation()
  if (item.account_id === null) return <small className="muted">全局</small>
  const identity = accountMap.get(item.account_id) ?? {
    id: item.account_id, label: item.account_label, nickname: item.account_nickname, archived_at: item.account_archived_at,
  }
  const params = new URLSearchParams(search)
  for (const key of ['page', 'job_page', 'download_page', 'event_page', 'job_id']) params.delete(key)
  params.set('account_id', String(item.account_id))
  return <Link className="pill" to={{ pathname, search: params.toString(), hash }}><AccountBadge account={identity} label /></Link>
}

const syncScopes = ['all', 'like', 'bookmark', 'collections', 'single_collection'] as const

function Filter({ label, value, options, onChange }: {
  label: string; value?: string; options: Record<string, string>; onChange: (value?: string) => void
}) {
  return <select aria-label={label} value={value ?? ''} onChange={(event) => onChange(event.target.value || undefined)}>
    <option value="">{label} · 全部</option>
    {Object.entries(options).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
  </select>
}

export function TriggerSync() {
  const { nonArchivedAccounts, activeAccounts, selectedAccount, selectedAccountId, showAccountContext,
    collections, listJobForAccount, updateJob, notify } = useVault()
  const [targetAccountId, setTargetAccountId] = useState<number>()
  const account = selectedAccountId === undefined
    ? nonArchivedAccounts.find(({ id }) => id === targetAccountId) ?? pickActiveAccount(activeAccounts) ?? nonArchivedAccounts[0]
    : selectedAccount
  const listJob = account && listJobForAccount(account.id)
  const idleAccounts = activeAccounts.filter(({ id }) => !listJobForAccount(id))
  const action = useAction()
  const [scope, setScope] = useState<typeof syncScopes[number]>('all')
  const [target, setTarget] = useState('')
  const [mode, setMode] = useState<'incremental' | 'deep'>('incremental')
  const targetId = positiveId(target)
  const available = collections.data?.some((item) => item.id === targetId && item.account_id === account?.id && item.state === 'present')
  const disabled = account?.is_archived || account?.auth_status !== 'active' || Boolean(listJob) || action.pending || (scope === 'single_collection' && !available)
  return <section className="panel stack" aria-labelledby="trigger-title">
    <div className="panel-heading"><h2 id="trigger-title">手动触发同步</h2></div>
    {selectedAccountId === undefined && nonArchivedAccounts.length >= 2 && <div className="row wrap">
      {idleAccounts.map((target) => <button type="button" key={target.id} className="button small" disabled={action.pending}
        onClick={() => void action.run(async () => {
          try {
            const job = await api.trigger({ account_id: target.id, scope: 'all', mode: 'incremental' })
            updateJob(job)
            notify(`${accountLabel(target)} · 同步任务 #${job.id} 已入队`)
          } finally { refreshAfterJob() }
        })}><RefreshCw size={14} />同步 {accountLabel(target)}</button>)}
    </div>}
    <form className="stack" onSubmit={(event) => {
      event.preventDefault()
      if (!account || disabled) return
      void action.run(async () => {
        const request: JobInput = scope === 'single_collection'
          ? { account_id: account.id, scope, mode, collection_id: targetId! }
          : { account_id: account.id, scope, mode, collection_id: null }
        try {
          const job = await api.trigger(request)
          updateJob(job)
          notify(`同步任务 #${job.id} 已入队`)
        } catch (error) {
          if (error instanceof ApiError && error.status === 409) notify(errorText(error.code, error.message), 'warn')
          throw error
        } finally { refreshAfterJob() }
      })
    }}>
      {showAccountContext && (selectedAccount || nonArchivedAccounts.length > 0) && <label className="field">目标账号
        <AccountSelect accounts={selectedAccount ? [selectedAccount] : nonArchivedAccounts} value={account?.id}
          onChange={(id) => { setTargetAccountId(id); setTarget('') }} label="目标账号" disabled={Boolean(selectedAccount) || action.pending} />
      </label>}
      <label className="field">同步范围<select value={scope} onChange={(event) => setScope(event.target.value as typeof scope)}>
        {syncScopes.map((key) => <option value={key} key={key}>{scopeLabels[key]}</option>)}
      </select></label>
      {scope === 'single_collection' && <label className="field">目标收藏夹<select value={target} required onChange={(event) => setTarget(event.target.value)}>
        <option value="">{collections.loading ? '正在读取收藏夹…' : '选择一个收藏夹'}</option>
        {collections.data?.filter((item) => item.account_id === account?.id).map((item) => <option key={item.id} value={item.id}
          disabled={item.state !== 'present'}>{item.name}{item.state !== 'present' && '（源站已移除）'}</option>)}
      </select><ErrorNotice error={collections.error} retry={collections.reload} /></label>}
      <fieldset className="stack tight"><legend>同步模式</legend>
        <label className={`mode-choice ${mode === 'incremental' ? 'selected' : ''}`}>
          <input type="radio" name="sync-mode" value="incremental" checked={mode === 'incremental'} onChange={() => setMode('incremental')} />
          <span><strong>增量同步（推荐）</strong><small>优先抓取新作品，支持续接首次回填。</small></span>
        </label>
        <label className={`mode-choice ${mode === 'deep' ? 'selected' : ''}`}>
          <input type="radio" name="sync-mode" value="deep" checked={mode === 'deep'} onChange={() => setMode('deep')} />
          <span><strong>深度对账（低频）</strong><small>完整遍历后更新移除关系，继续保留本地媒体。</small></span>
        </label>
      </fieldset>
      {mode === 'deep' && <p className="notice tone-warn">深度对账的请求量较高，中途取消将跳过失效对账。</p>}
      <ErrorNotice error={action.error} />
      <button className="button primary fit" type="submit" disabled={disabled}><CirclePlay size={16} />
        {listJob ? '列表同步进行中' : action.pending ? '正在提交…' : mode === 'deep' ? '确认并执行深度对账' : '执行增量同步'}</button>
      {account?.auth_status !== 'active' && <span className="muted"><Link to={account ? accountSettingsLink(account.id) : '/settings#account'}>账号状态 · {account ? accountLabels[account.auth_status] : '待配置'}</Link></span>}
    </form>
    {!!account?.sync_cursors.length && <details className="inline-details"><summary>{showAccountContext && `${accountLabel(account)} · `}各维度回填与对账游标</summary>
      <ul className="stack tight">
        {account.sync_cursors.map((cursor) => <li className="cursor-row" key={cursor.scope_key}>
          <span className="break-text">{scopeLabels[cursor.scope_key as keyof typeof scopeLabels] ?? cursor.scope_key}</span>
          <Pill tone={cursor.backfill_completed ? 'ok' : 'neutral'}>{cursor.backfill_completed ? '已完成' : '回填中'}</Pill>
          <small>增量 <Time value={cursor.last_incremental_at} mode="short" /> · 深扫 <Time value={cursor.last_deep_sync_at} mode="short" /></small>
        </li>)}
      </ul>
    </details>}
  </section>
}

const downloadTabs: Record<string, { label: string; status?: DownloadStatus[] }> = {
  active: { label: '活跃中', status: ['queued', 'running'] },
  issues: { label: '失败与过期', status: ['failed', 'url_expired'] },
  succeeded: { label: '已完成', status: ['succeeded'] },
  canceled: { label: '已取消', status: ['canceled'] },
  all: { label: '全部' },
}

function DownloadRow({ item }: { item: DownloadView }) {
  const progress = useTaskProgress(item.id)
  const live = item.status === 'running' ? progress : undefined
  const current = live?.bytes_downloaded ?? item.bytes_downloaded
  const total = live?.bytes_total ?? item.bytes_total
  const ratio = total ? current / total : null
  const retryable = item.status === 'failed' || item.status === 'url_expired'
  const { accountMap, activeAccounts, selectedAccount, selectedAccountId, showAccountContext, notify, updateJob } = useVault()
  const account = item.account_id === null ? undefined : accountMap.get(item.account_id)
  const retryAllowed = !selectedAccount?.is_archived && (account ? !account.is_archived && account.auth_status === 'active' : activeAccounts.length > 0)
  const action = useAction()
  const role = item.asset_role ? assetLabels[item.asset_role] : `资产 #${item.asset_id}`
  return <li className="download-row stack tight">
    <div className="spread wrap">
      <div className="row download-identity"><span className="subtle nowrap">{role}{item.asset_sort_order > 0 && ` #${String(item.asset_sort_order).padStart(3, '0')}`}</span>
        <Link className="truncate" title={item.work_desc || item.aweme_id} to={withAccountParam(`/works/${item.work_id}`, selectedAccountId)}>{item.work_desc || (item.aweme_id ? `作品 ${item.aweme_id}` : `作品 #${item.work_id}`)}</Link></div>
      {showAccountContext && selectedAccountId === undefined && <AccountAttribution item={item} />}
      <DownloadRetryMeta item={item} workId={item.work_id} />
    </div>
    {item.status === 'running' && <><ProgressBar value={ratio} />
      <div className="spread muted"><small><Bytes value={current} /> / <Bytes value={total} />{ratio !== null && ` · ${Math.min(100, Math.floor(ratio * 100))}%`}</small>
        {live?.bytesPerSec != null && <small>{formatRate(live.bytesPerSec)}</small>}</div></>}
    {retryable && <div className="spread">
      <div className="stack tight break-text">{item.status === 'url_expired' && !item.retry_scheduled && <small className="muted">媒体链接已过期，重试时会刷新作品详情。</small>}
        {item.last_error && <details className="inline-details"><summary>查看下载错误</summary><p>{item.last_error}</p></details>}
</div>
      <button type="button" className="button small" disabled={action.pending || !retryAllowed} title="重试该作品全部待下载与失败资产"
        onClick={() => void action.run(async () => {
          const job = await api.retryWork(item.work_id, account?.id)
          updateJob(job)
          notify(`重试任务 #${job.id} 已入队`)
          refreshAfterJob()
        })}>立即重试</button>
    </div>}
    <ErrorNotice error={action.error} />
  </li>
}

export function DownloadQueue({ params, change }: PanelProps) {
  const tab = enumParam(params.get('download_status'), downloadTabs) ?? 'active'
  const status = downloadTabs[tab]?.status
  const page = positiveId(params.get('download_page')) ?? 1
  const { selectedAccountId, selectedAccount, allAccounts, nonArchivedAccounts, activeAccounts, notify, updateJob } = useVault()
  const rows = useResource(`downloads:${selectedAccountId}:${tab}:${page}`,
    (signal) => api.downloads({ account_id: selectedAccountId, status, page, page_size: 20 }, signal), 'downloads')
  const { mutate } = rows
  useEffect(() => onStream('download.updated', (event) => {
    if (selectedAccountId !== undefined && event.account_id !== selectedAccountId) return
    mutate((data) => {
      const visible = data.items.some((item) => item.id === event.id)
      if (!visible) return data
      if (status && !status.includes(event.status)) return { ...data, total: Math.max(0, data.total - 1), items: data.items.filter((item) => item.id !== event.id) }
      return { ...data, items: data.items.map((item) => item.id === event.id ? { ...item, ...event } : item) }
    })
  }), [mutate, status, selectedAccountId])
  const action = useAction()
  const targets = selectedAccount ? activeAccounts.filter(({ id }) => id === selectedAccount.id) : activeAccounts
  const retryLabel = allAccounts.length > 1 && selectedAccountId !== undefined ? '重试本账号失败' : '重试全部失败'
  function retry(account: AccountView) {
    void action.run(async () => {
      const job = await api.retryFailed(account.id)
      updateJob(job)
      refreshAfterJob()
      notify(`重试任务 #${job.id} 已入队`)
    })
  }
  return <section className="panel stack" aria-labelledby="downloads-title">
    <div className="panel-heading"><h2 id="downloads-title">下载队列</h2>
      {!selectedAccount && nonArchivedAccounts.length >= 2 ? <details className="popover account-sync-menu" onKeyDown={(event) => {
        if (event.key !== 'Escape' || !event.currentTarget.open) return
        event.preventDefault()
        event.stopPropagation()
        event.currentTarget.open = false
        event.currentTarget.querySelector('summary')?.focus()
      }}>
        <summary className="button small"><RefreshCw size={14} />{retryLabel}</summary>
        <div className="popover-panel">
          {nonArchivedAccounts.map((account) => <button type="button" key={account.id} className="button flat small"
            disabled={action.pending || account.auth_status !== 'active'}
            title={accountLabels[account.auth_status]} onClick={(event) => {
              const details = event.currentTarget.closest('details')
              if (details) details.open = false
              retry(account)
            }}><AccountBadge account={account} label /></button>)}
        </div>
      </details> : <button type="button" className="button small" disabled={action.pending || !targets.length}
        onClick={() => { if (targets[0]) retry(targets[0]) }}><RefreshCw size={14} />{retryLabel}</button>}
    </div>
    <div className="segmented options fit" role="group" aria-label="下载状态">
      {Object.entries(downloadTabs).map(([key, item]) => <button type="button" key={key} className={key === tab ? 'selected' : ''}
        aria-pressed={key === tab} onClick={() => change({ download_status: key === 'active' ? undefined : key, download_page: undefined })}>{item.label}</button>)}
    </div>
    <ErrorNotice error={action.error} /><ErrorNotice error={rows.error} retry={rows.reload} />
    {rows.loading && <p className="muted" role="status">正在加载下载队列…</p>}
    {rows.data?.items.length === 0 && <p className="panel-empty">当前筛选下暂无下载任务。{page > 1 && <button type="button" className="button small" onClick={() => change({ download_page: undefined })}>返回第一页</button>}</p>}
    {!!rows.data?.items.length && <ul className="download-list">{rows.data.items.map((item) => <DownloadRow key={item.id} item={item} />)}</ul>}
    {rows.data && <Pagination {...rows.data} pageSize={rows.data.page_size} onPage={(value) => change({ download_page: value > 1 ? String(value) : undefined })} />}
  </section>
}

function JobTime({ item }: { item: JobView }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (item.status !== 'running') return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [item.status])
  const elapsed = item.started_at && (item.finished_at || item.status === 'running')
    ? (item.finished_at ? Date.parse(item.finished_at) : now) - Date.parse(item.started_at) : undefined
  return <><Time value={item.started_at ?? item.created_at} mode="short" />
    {elapsed !== undefined && <small className="table-sub">{formatDuration(elapsed) || '00:00'}</small>}</>
}

function JobDetails({ id, close }: { id: number; close: () => void }) {
  const details = useResource(String(id), (signal) => api.job(id, signal), `job:${id}`)
  const { selectedAccountId } = useVault()
  const item = details.data && (selectedAccountId === undefined || details.data.account_id === selectedAccountId) ? details.data : undefined
  return <aside className="job-details stack tight" aria-label={`任务 #${id} 详情`}>
    <div className="spread"><strong>任务 #{id}</strong><button className="button small icon-button" type="button" aria-label="关闭任务详情" onClick={close}><X size={15} /></button></div>
    <ErrorNotice error={details.error} retry={details.reload} />
    {details.data && !item && <p className="muted">此任务属于其他账号。</p>}
    {details.loading && <p className="muted" role="status">正在加载任务详情…</p>}
    {item && <><div className="row wrap"><Pill tone={statusTone(item.status)}>{jobLabels[item.status]}</Pill>
      <span>{scopeLabels[item.scope]} · {modeLabels[item.mode]}</span><Time value={item.started_at ?? item.created_at} />
      {item.current_stage && <code>{item.current_stage}</code>}</div>
      {item.error_code && <code>{item.error_code}</code>}
      {item.error_message && <p className="break-text">{item.error_message}</p>}</>}
  </aside>
}

export function JobsHistory({ params, change }: PanelProps) {
  const status = enumParam(params.get('job_status'), jobLabels)
  const scope = enumParam(params.get('job_scope'), scopeLabels)
  const page = positiveId(params.get('job_page')) ?? 1
  const expanded = positiveId(params.get('job_id'))
  const { selectedAccountId, showAccountContext, selectedAccount, updateJob, notify } = useVault()
  const showAttribution = showAccountContext && selectedAccountId === undefined
  const rows = useResource(`jobs:${selectedAccountId}:${status}:${scope}:${page}`,
    (signal) => api.jobs({ account_id: selectedAccountId, status, scope, page, page_size: 20 }, signal), 'jobs')
  const action = useAction()
  const [canceling, setCanceling] = useState<JobView>()
  const { mutate } = rows
  useEffect(() => onStream('job.updated', (view) => {
    if (selectedAccountId !== undefined && view.account_id !== selectedAccountId) return
    mutate((data) => {
      if (!data.items.some((item) => item.id === view.id)) return data
      if (status && status !== view.status) return { ...data, total: Math.max(0, data.total - 1), items: data.items.filter((item) => item.id !== view.id) }
      return { ...data, items: data.items.map((item) => item.id === view.id ? view : item) }
    })
  }), [mutate, status, selectedAccountId])
  function cancel(item: JobView) {
    void action.run(async () => {
      const result = await api.cancel(item.id)
      mutate((data) => ({ ...data, items: data.items.map((row) => row.id === item.id ? result : row) }))
      updateJob(result)
      refreshAfterJob()
      invalidate(`job:${item.id}`)
      setCanceling(undefined)
      notify(result.status === 'canceled' ? `任务 #${item.id} 已取消`
        : activeJob(result.status) ? `任务 #${item.id} 正在协作停止` : `任务 #${item.id} · ${jobLabels[result.status]}`)
    })
  }
  return <section className="panel stack" id="history" aria-labelledby="history-title">
    <div className="panel-heading"><h2 id="history-title">历史同步任务</h2>
      <div className="row wrap">
        <Filter label="状态" value={status} options={jobLabels} onChange={(value) => change({ job_status: value, job_page: undefined })} />
        <Filter label="范围" value={scope} options={scopeLabels} onChange={(value) => change({ job_scope: value, job_page: undefined })} />
        <button type="button" className="button icon-button" aria-label="刷新历史任务" title="刷新历史任务" onClick={rows.reload}><RefreshCw size={15} /></button>
      </div>
    </div>
    <ErrorNotice error={rows.error} retry={rows.reload} />{!canceling && <ErrorNotice error={action.error} />}
    {expanded && <JobDetails id={expanded} close={() => change({ job_id: undefined })} />}
    {rows.loading && <p className="muted" role="status">正在加载历史任务…</p>}
    {rows.data?.items.length === 0 && <p className="panel-empty">当前筛选下暂无同步任务。{page > 1 && <button type="button" className="button small" onClick={() => change({ job_page: undefined })}>返回第一页</button>}</p>}
    {!!rows.data?.items.length && <div className="table-scroll"><table className="data-table">
      <thead><tr>{['任务', ...(showAttribution ? ['账号'] : []), '模式 / 触发', '状态', '页数', '发现 / 新增 / 更新', '新失效', '下载', '时间 / 耗时', '操作'].map((title, index) =>
        <th key={title} className={index >= (showAttribution ? 4 : 3) && index <= (showAttribution ? 7 : 6) ? 'number' : undefined} scope="col">{title}</th>)}</tr></thead>
      <tbody>{rows.data.items.map((item) => <tr key={item.id} className={item.id === expanded ? 'highlighted' : ''}>
        <td><button className="text-button" type="button" aria-expanded={item.id === expanded} onClick={() => change({ job_id: item.id === expanded ? undefined : String(item.id) })}>
          <code>#{item.id}</code> {scopeLabels[item.scope]}</button>
          {item.scope === 'single_collection' && positiveId(item.target_ref) && <Link className="table-sub" to={`/collections/${item.target_ref}`}>查看收藏夹</Link>}
          {item.scope === 'manual_url' && item.target_ref && <Link className="table-sub mono" to={withAccountParam('/?' + new URLSearchParams({ q: item.target_ref }), selectedAccountId)}>{item.target_ref}</Link>}</td>
        {showAttribution && <td><AccountAttribution item={item} /></td>}
        <td>{modeLabels[item.mode]}<small className="table-sub">{triggerLabels[item.trigger]}</small></td>
        <td><Pill tone={statusTone(item.status)} dot>{jobLabels[item.status]}</Pill>
          {item.current_stage && <small className="table-sub truncate" title={item.current_stage}>{item.current_stage === 'canceling' ? '协作取消中' : item.current_stage}</small>}
          {item.error_code && <button type="button" className="text-button table-sub mono" onClick={() => change({ job_id: String(item.id) })}>{item.error_code}</button>}</td>
        <td className="number">{item.pages_fetched}</td><td className="number">{item.works_seen} / +{item.works_created} / {item.works_updated}</td>
        <td className={`number ${item.works_disappeared ? 'preserved-text' : ''}`}>{item.works_disappeared}</td>
        <td className="number">{item.assets_downloaded}{item.assets_failed > 0 && <small className="table-sub text-danger">{item.assets_failed} 失败</small>}</td>
        <td className="job-time"><JobTime item={item} /></td>
        <td>{activeJob(item.status) && <button type="button" className="button small" disabled={action.pending || selectedAccount?.is_archived || Boolean(item.account_archived_at) || item.current_stage === 'canceling'}
          onClick={() => item.mode === 'deep' ? (action.setError(undefined), setCanceling(item)) : cancel(item)}>取消</button>}</td>
      </tr>)}</tbody>
    </table></div>}
    {rows.data && <Pagination {...rows.data} pageSize={rows.data.page_size} onPage={(value) => change({ job_page: value > 1 ? String(value) : undefined })} />}
    {canceling && <Dialog title={`取消深度对账 #${canceling.id}`} onClose={() => setCanceling(undefined)} dismissible={!action.pending}>
      <div className="dialog-body stack"><p>任务将在当前操作完成后协作停止，并跳过本次失效对账。</p>
        <ErrorNotice error={action.error} /><div className="actions">
          <button type="button" className="button" disabled={action.pending} onClick={() => setCanceling(undefined)}>继续运行</button>
          <button type="button" className="button danger" disabled={action.pending} onClick={() => cancel(canceling)}>确认取消任务</button>
        </div></div>
    </Dialog>}
  </section>
}

export function EventsFeed({ params, change }: PanelProps) {
  const level = enumParam(params.get('level'), levelLabels)
  const category = enumParam(params.get('category'), eventCategoryLabels)
  const unread = params.get('unacknowledged_only') === 'true'
  const page = positiveId(params.get('event_page')) ?? 1
  const { selectedAccountId, showAccountContext, stats, notify } = useVault()
  const showAttribution = showAccountContext && selectedAccountId === undefined
  const rows = useResource(`events:${selectedAccountId}:${level}:${category}:${unread}:${page}`,
    (signal) => api.events({ account_id: selectedAccountId, page, page_size: 50, level, category, unacknowledged_only: unread || undefined }, signal), 'events')
  const action = useAction()
  const { mutate } = rows
  useEffect(() => onStream('event.created', (event) => {
    if ((selectedAccountId !== undefined && event.account_id !== selectedAccountId) || page !== 1 || (level && event.level !== level) || (category && event.category !== category) || (unread && event.acknowledged_at)) return
    mutate((data) => data.items.some((item) => item.id === event.id) ? data : { ...data, total: data.total + 1,
      items: [...data.items, event].sort((a, b) => b.id - a.id).slice(0, data.page_size) })
  }), [category, level, mutate, page, unread, selectedAccountId])

  return <section className="panel stack" id="events" aria-labelledby="events-title">
    <div className="panel-heading"><h2 id="events-title">系统事件与告警</h2>
      <div className="row wrap">
        <Filter label="级别" value={level} options={levelLabels} onChange={(value) => change({ level: value, event_page: undefined })} />
        <Filter label="分类" value={category} options={eventCategoryLabels} onChange={(value) => change({ category: value, event_page: undefined })} />
        <label className="checkbox"><input type="checkbox" checked={unread}
          onChange={(event) => change({ unacknowledged_only: event.target.checked ? 'true' : undefined, event_page: undefined })} />仅看未读</label>
        <button type="button" className="button small" disabled={action.pending || !(stats.data?.unacknowledged_events || rows.data?.items.some((item) => !item.acknowledged_at))}
          onClick={() => void action.run(async () => {
            const result = await api.ackAll(selectedAccountId)
            invalidate('events', 'stats')
            notify(`已标记 ${result.acknowledged_count} 条事件`)
          })}>{selectedAccountId === undefined ? '全部已读' : '本账号全部已读'}</button>
      </div>
    </div>
    <ErrorNotice error={action.error} /><ErrorNotice error={rows.error} retry={rows.reload} />
    {rows.loading && <p className="muted" role="status">正在加载系统事件…</p>}
    {rows.data?.items.length === 0 && <p className="panel-empty">当前筛选下暂无系统事件。{page > 1 && <button type="button" className="button small" onClick={() => change({ event_page: undefined })}>返回第一页</button>}</p>}
    {!!rows.data?.items.length && <ol className="event-list">
      {rows.data.items.map((item) => <li key={item.id} className={`event-row ${!item.acknowledged_at ? `unread tone-${item.level === 'info' ? 'progress' : statusTone(item.level)}` : ''}`}>
        <div className="stack tight"><div className="row wrap"><Pill tone={item.level === 'info' ? 'neutral' : statusTone(item.level)}>{levelLabels[item.level]}</Pill>
          {showAttribution && <AccountAttribution item={item} />}<span className="muted">{eventCategoryLabels[item.category]}</span><code className="break-text">{item.code}</code><Time value={item.created_at} /></div>
          <p className="break-text">{errorText(item.code, item.message)}</p>
          {(item.job_id || item.work_id) && <div className="row wrap">
            {item.job_id && <a className="pill" href="#history" onClick={(event) => {
              change({ job_id: String(item.job_id) })
              event.preventDefault()
              document.getElementById('history')?.scrollIntoView()
            }}>任务 #{item.job_id}</a>}
            {item.work_id && <Link className="pill" to={withAccountParam(`/works/${item.work_id}`, selectedAccountId)}>查看作品</Link>}
          </div>}
          {item.detail && <details className="inline-details"><summary>查看事件详情</summary><pre className="json-view"><code>{JSON.stringify(item.detail, null, 2)}</code></pre></details>}
        </div>
        {item.acknowledged_at ? <small className="muted nowrap">已读</small>
          : <button type="button" className="button small" disabled={action.pending} onClick={() => void action.run(async () => {
            const result = await api.ack(item.id)
            mutate((data) => ({ ...data, total: unread ? Math.max(0, data.total - 1) : data.total,
              items: unread ? data.items.filter((row) => row.id !== result.id) : data.items.map((row) => row.id === result.id ? result : row) }))
            invalidate('events', 'stats')
          })}>标为已读</button>}
      </li>)}
    </ol>}
    {rows.data && <Pagination {...rows.data} pageSize={rows.data.page_size} onPage={(value) => change({ event_page: value > 1 ? String(value) : undefined })} />}
  </section>
}

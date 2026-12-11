import { Archive, Plus, RotateCcw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { DashboardResponse } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useActiveDownloadsSummary } from '../../stores/downloadProgressStore'
import { formatBytes, formatNumber, formatRate } from '../../utils/format'
import { accountLabels, formatJobSummary } from '../../utils/labels'
import { AccountBadge } from '../AccountBadge'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { SyncMenu } from '../SyncMenu'
import { ErrorNotice, ProgressBar } from '../ui'

const downloadIssues = '/jobs?download_status=issues'

function CompletionRing({ summary, status }: { summary: DashboardResponse['summary']; status: DashboardResponse['distributions']['by_archive_status'] }) {
  const eligible = Math.max(0, summary.total_works - summary.metadata_only_works)
  const percent = eligible ? Math.min(100, Math.round(summary.archived_works / eligible * 100)) : 0
  const segments = [
    { tone: 'ok', count: status.archived },
    { tone: 'progress', count: status.downloading + status.pending },
    { tone: 'warn', count: status.partial },
    { tone: 'danger', count: status.failed },
  ].filter(({ count }) => count > 0)
  const total = segments.reduce((sum, { count }) => sum + count, 0)

  return <div className="dashboard-ring" role="img" aria-label={eligible ? `归档完成率 ${percent}%` : '暂无可归档作品'}>
    <svg width="120" height="120" viewBox="0 0 120 120" aria-hidden="true">
      <circle className="dashboard-ring-track" cx="60" cy="60" r="52" />
      {segments.map(({ tone, count }, index) => {
        const start = segments.slice(0, index).reduce((sum, segment) => sum + segment.count, 0) / total * 100
        const length = count / total * 100
        const gap = segments.length > 1 ? Math.min(1.5, length / 3) : 0
        return <circle key={tone} className={`dashboard-ring-segment tone-${tone}`} cx="60" cy="60" r="52" pathLength="100"
          strokeDasharray={`${length - gap} ${100 - length + gap}`} strokeDashoffset={-(start + gap / 2)} transform="rotate(-90 60 60)" />
      })}
    </svg>
    <div aria-hidden="true"><strong>{eligible ? `${percent}%` : '—'}</strong><small>完成率</small></div>
  </div>
}

function RetryFailed({ count }: { count: number }) {
  const { activeAccounts, nonArchivedAccounts, selectedAccount, selectedAccountId, runningJobs, notify, updateJob, writePause } = useVault()
  const action = useAction()
  const account = selectedAccountId === undefined ? activeAccounts[0] : activeAccounts.find(({ id }) => id === selectedAccountId)
  const chooseAccount = selectedAccountId === undefined && nonArchivedAccounts.length >= 2
  const busy = (id: number) => runningJobs.some((job) => job.account_id === id && job.scope === 'retry_downloads')
  const unavailable = selectedAccount?.is_archived ? '已归档账号视角为只读，无法重试。'
    : selectedAccountId !== undefined ? '当前账号尚未就绪，无法重试。' : '全库没有可用的活跃账号，无法重试。'
  const label = `重试失败 (${formatNumber(count)})`
  function retry(accountId: number) {
    if (writePause) return
    void action.run(async () => {
      const job = await api.retryFailed(accountId)
      updateJob(job)
      refreshAfterJob()
      notify('失败下载的重试任务已入队。')
    })
  }

  return <>
    {chooseAccount && !writePause ? <details className="popover account-sync-menu dashboard-retry-menu" onKeyDown={(event) => {
      if (event.key !== 'Escape' || !event.currentTarget.open) return
      event.preventDefault()
      event.stopPropagation()
      event.currentTarget.open = false
      event.currentTarget.querySelector('summary')?.focus()
    }}>
      <summary className="button dashboard-retry" title={activeAccounts.length === 0 ? unavailable : undefined}><RotateCcw size={14} />{label}</summary>
      <div className="popover-panel">
        {nonArchivedAccounts.map((target) => <button className="button flat small" key={target.id} type="button"
          disabled={action.pending || target.auth_status !== 'active' || busy(target.id)}
          title={accountLabels[target.auth_status]} onClick={(event) => {
            const menu = event.currentTarget.closest('details')
            if (menu) {
              menu.open = false
              menu.querySelector('summary')?.focus()
            }
            retry(target.id)
          }}><AccountBadge account={target} label />{target.auth_status !== 'active' && <small>{accountLabels[target.auth_status]}</small>}</button>)}
      </div>
    </details> : <button type="button" className="button dashboard-retry"
      disabled={!!writePause || action.pending || !account || busy(account.id)} title={writePause?.message ?? (account ? undefined : unavailable)}
      onClick={() => { if (account) retry(account.id) }}>
      <RotateCcw size={14} />{label}
    </button>}
    {action.error != null && <div className="dashboard-action-error"><ErrorNotice error={action.error} /></div>}
  </>
}

function LiveProgress({ runningDownloads }: { runningDownloads: number }) {
  const { selectedAccountId, runningJobs } = useVault()
  const active = useActiveDownloadsSummary(selectedAccountId)
  const count = active.count || runningDownloads
  const job = runningJobs.find(({ status, scope, account_id }) => status === 'running' && scope !== 'manual_url' && scope !== 'retry_downloads'
    && (selectedAccountId === undefined || account_id === selectedAccountId))
  if (!count && !job) return null

  return <div className="dashboard-live glass-pill">
    <div className="spread wrap">
      <span className="row"><i className="status-dot pulse" aria-hidden="true" />
        {count ? `正在下载 ${formatNumber(count)} 个媒体` : job && formatJobSummary(job)}
      </span>
      {active.count > 0 && <small>{formatBytes(active.bytesDownloaded)}{active.bytesTotal != null && ` / ${formatBytes(active.bytesTotal)}`}
        {active.bytesPerSec > 0 && ` · ${formatRate(active.bytesPerSec)}`}</small>}
    </div>
    <ProgressBar label={count ? '活跃下载进度' : '同步进行中'} value={active.bytesTotal ? active.bytesDownloaded / active.bytesTotal : null} />
  </div>
}

export function DashboardHero({ data, empty, scoped, openIngest }: {
  data: DashboardResponse; empty: boolean; scoped: (path: string) => string; openIngest: () => void
}) {
  const { summary, downloads, distributions } = data
  const metrics = [
    { label: '已归档', count: summary.archived_works, to: '/?archive_status=archived', tone: 'ok' },
    { label: '下载 / 排队', count: downloads.running + downloads.queued, to: '/jobs', tone: 'progress' },
    { label: '失败 / 需关注', count: downloads.attention_total, to: downloadIssues, tone: 'danger' },
    { label: '失效已留存', count: summary.unavailable_retained_works, to: '/?availability=unavailable', tone: 'preserved' },
  ]
  return <section className="panel dashboard-card dashboard-wide dashboard-hero" aria-labelledby="dashboard-title">
    <header className="dashboard-card-head">
      <h1 className="dashboard-title" id="dashboard-title">归档总览</h1>
      <div className="dashboard-hero-actions">
        {!empty && <SyncMenu quick quickLabel="立即同步" />}
        {downloads.manual_attention > 0 && <RetryFailed count={downloads.manual_attention} />}
        <button type="button" className="button glass-pill" aria-haspopup="dialog" onClick={() => openIngest()}><Plus size={15} />单链归档</button>
      </div>
    </header>
    {empty ? <div className="dashboard-empty-hero">
      <span className="empty-icon"><Archive size={24} aria-hidden="true" /></span>
      <div><h2>档案库还是空的</h2><p className="muted">添加抖音账号来同步点赞和收藏，或从本地文件开始归档。</p></div>
      <div className="row wrap">
        <Link className="button primary" to="/settings?action=new-account">添加账号</Link>
        <Link className="button glass-pill" to="/import">本地导入</Link>
      </div>
    </div> : <div className="dashboard-hero-body">
      <CompletionRing summary={summary} status={distributions.by_archive_status} />
      <div className="dashboard-metrics">
        {metrics.map(({ label, count, to, tone }) => <Link key={label} to={scoped(to)} className={`tone-${tone}`}>
          <strong>{formatNumber(count)}</strong><span>{label}</span>
        </Link>)}
      </div>
    </div>}
    <LiveProgress runningDownloads={downloads.running} />
  </section>
}

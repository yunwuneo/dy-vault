import { Check, ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { ArchiveStatus, DashboardAttentionDownload, DashboardResponse } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { accountCookieLink, accountSettingsLink, isArchived } from '../../utils/accounts'
import { formatNumber } from '../../utils/format'
import { archiveLabels, assetLabels, statusTone } from '../../utils/labels'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { ErrorNotice } from '../ui'

const statuses: ArchiveStatus[] = ['archived', 'downloading', 'pending', 'partial', 'metadata_only', 'failed']

function AttentionRow({ item, scoped }: { item: DashboardAttentionDownload; scoped: (path: string) => string }) {
  const action = useAction()
  const { accountMap, activeAccounts, selectedAccount, updateJob, notify, writePause } = useVault()
  const account = item.account_id === null ? undefined : accountMap.get(item.account_id)
  const archivedView = selectedAccount && isArchived(selectedAccount)
  const archivedAccount = account ? isArchived(account) : Boolean(item.account_archived_at)
  const recovery = !archivedView && !archivedAccount && account && account.auth_status !== 'active' ? account : undefined
  const needsCookie = recovery?.auth_status === 'session_expired'
  const retryDisabled = writePause?.message ?? (archivedView ? '已归档账号视角为只读，无法重试。'
    : archivedAccount ? '此下载所属账号已归档，无法重试。'
    : activeAccounts.length === 0 ? '全库没有可用的活跃账号，无法重试。'
    : item.account_id !== null && !account ? '暂时无法读取此下载所属账号，无法重试。' : undefined)
  const paused = item.retry_state === 'paused_account'
  const state = paused ? '账号暂停' : item.retry_state === 'exhausted' ? '已耗尽' : item.status === 'url_expired' ? '过期' : '失败'
  const title = item.work_desc || `作品 ${item.aweme_id}`
  return <li className="dashboard-attention-row">
    <Link className="truncate dashboard-work-link" to={scoped(`/works/${item.work_id}`)} title={title}>{title}</Link>
    <small className="dashboard-attention-state"><span>{assetLabels[item.asset_role]} · </span>{state}</small>
    {recovery ? <Link className="button small flat" to={needsCookie ? accountCookieLink(recovery.id) : accountSettingsLink(recovery.id)}>
      {needsCookie ? '更新 Cookie' : '恢复账号'}
    </Link> : <button type="button" className="button small flat" disabled={action.pending || Boolean(retryDisabled)}
      title={retryDisabled} onClick={() => void action.run(async () => {
        const job = await api.retryWork(item.work_id, account?.id)
        updateJob(job)
        refreshAfterJob()
        notify('作品重试任务已入队。')
      })}>重试</button>}
    <ErrorNotice error={action.error} />
  </li>
}

export function ArchiveStatusCard({ downloads, status, scoped }: {
  downloads: DashboardResponse['downloads']; status: Record<ArchiveStatus, number>; scoped: (path: string) => string
}) {
  return <section className="panel dashboard-card dashboard-narrow" aria-labelledby="archive-status-title">
    <header className="dashboard-card-head"><h2 id="archive-status-title">归档状态</h2></header>
    <div className="dashboard-statuses">
      {statuses.map((key) => <Link key={key} to={scoped(`/?archive_status=${key}`)}>
        <i className={`status-dot tone-${statusTone(key)}`} aria-hidden="true" />
        <span>{archiveLabels[key]}</span><strong>{formatNumber(status[key])}</strong>
      </Link>)}
    </div>
    <div className="dashboard-card-section">
      <div className="spread wrap">
        <h3>需要关注</h3>
        {downloads.attention_total > 0 && <Link className="dashboard-more" to={scoped('/jobs?download_status=issues')}>
          查看全部 ({formatNumber(downloads.attention_total)})<ChevronRight size={13} aria-hidden="true" />
        </Link>}
      </div>
      {downloads.attention_items.length > 0 ? <ul className="dashboard-attention">
        {downloads.attention_items.slice(0, 3).map((item) => <AttentionRow key={item.id} item={item} scoped={scoped} />)}
      </ul> : downloads.scheduled_retry > 0
        ? <p className="muted dashboard-activity-empty">{formatNumber(downloads.scheduled_retry)} 个下载等待自动重试。</p>
        : downloads.attention_total === 0 && <p className="row dashboard-ok"><Check size={15} aria-hidden="true" />当前无失败或过期下载</p>}
    </div>
  </section>
}

import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { AccountView, DashboardJobItem } from '../../api/types'
import { accountCookieLink, accountLabel, accountSettingsLink, compareAccountStatus } from '../../utils/accounts'
import { formatNumber } from '../../utils/format'
import { accountLabels, formatJobSummary, scopeLabels, statusTone } from '../../utils/labels'
import { AccountBadge } from '../AccountBadge'
import { Disclosure } from '../Disclosure'
import { useVault } from '../Layout/VaultProvider'
import { Time } from '../ui'

function AccountHealth({ account }: { account: AccountView }) {
  const { auth_status: status, id } = account
  const expired = status === 'session_expired'
  return <li className="dashboard-account">
    <AccountBadge account={account} label />
    <span className={`row tone-${statusTone(status)}`}>
      <i className="status-dot" aria-hidden="true" />{accountLabels[status]}
    </span>
    {status !== 'active' && <Link className="button small flat" to={expired ? accountCookieLink(id) : accountSettingsLink(id)}>
      {expired ? '更新 Cookie' : '处理'}
    </Link>}
  </li>
}

export function ActivityCard({ jobs, scoped }: { jobs: DashboardJobItem[]; scoped: (path: string) => string }) {
  const { nonArchivedAccounts, selectedAccountId, showAccountContext, accounts } = useVault()
  const visible = nonArchivedAccounts.filter(({ id }) => selectedAccountId === undefined || id === selectedAccountId).sort(compareAccountStatus)
  const rest = visible.slice(3)
  return <section className="panel dashboard-card dashboard-wide" aria-labelledby="dashboard-accounts-title">
    <header className="dashboard-card-head"><h2 id="dashboard-accounts-title">账号健康</h2></header>
    {visible.length > 0 ? <div>
      <ul className="dashboard-accounts">{visible.slice(0, 3).map((account) => <AccountHealth key={account.id} account={account} />)}</ul>
      {rest.length > 0 && <Disclosure variant="ghost" title={`其余 ${formatNumber(rest.length)} 个账号`} lazy>
        <ul className="dashboard-accounts">{rest.map((account) => <AccountHealth key={account.id} account={account} />)}</ul>
      </Disclosure>}
    </div> : <p className="muted">{accounts.loading ? '正在读取账号状态…' : accounts.error ? '暂时无法读取账号状态。' : '当前没有在用账号。'}</p>}
    <div className="dashboard-card-section">
      <h3>最近同步</h3>
      {jobs.length > 0 ? <ul className="dashboard-activity">
        {jobs.slice(0, 5).map((job) => {
          const name = showAccountContext && selectedAccountId === undefined
            ? accountLabel({ id: job.account_id, label: job.account_label, nickname: job.account_nickname }) : ''
          return <li key={job.id}><Link to={scoped(`/jobs?job_id=${job.id}#history`)}>
            <i className={`status-dot tone-${statusTone(job.status)}`} aria-hidden="true" />
            <span className="dashboard-activity-copy">
              <strong>{scopeLabels[job.scope]}{job.target_creator_nickname && <small> · {job.target_creator_nickname}</small>}{name && <small> · {name}</small>}</strong>
              <span>{formatJobSummary(job)}</span>
            </span>
            <Time value={job.finished_at ?? job.started_at ?? job.created_at} mode="relative" />
            <ChevronRight size={14} className="dashboard-activity-chevron" aria-hidden="true" />
          </Link></li>
        })}
      </ul> : <p className="muted dashboard-activity-empty">还没有同步记录。</p>}
    </div>
  </section>
}

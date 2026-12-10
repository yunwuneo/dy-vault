import { AlertOctagon, HardDrive, Info, KeyRound, ShieldAlert, ShieldOff, X } from 'lucide-react'
import { useState } from 'react'
import type { AccountView } from '../../api/types'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { accountCookieLink, accountLabel, accountSettingsLink, compareAccountStatus, isAccountAlert, withAccountParam } from '../../utils/accounts'
import { accountLabels } from '../../utils/labels'
import { AccountBadge } from '../AccountBadge'
import { formatBytes } from '../../utils/format'
import { ProbeButton } from '../settings/ProbeButton'
import { useVault } from './VaultProvider'

const importPath = '/settings?action=import-cookie'
const riskKey = 'dy_vault_non_loopback_dismissed'
const unconfiguredKey = 'dy_vault_unconfigured_dismissed'
type Banner = { id: string; title: string; text: string; tone: string; icon: typeof Info; actions?: ReactNode; dismiss?: () => void }

export function GlobalBanners() {
  const { nonArchivedAccounts, showAccountContext, accounts, auth, stats, settings } = useVault()
  const [showAbnormal, setShowAbnormal] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const { pathname } = useLocation()
  const [riskHidden, setRiskHidden] = useState(() => {
    try { return sessionStorage.getItem(riskKey) === 'true' } catch { return false }
  })
  const [unconfiguredHidden, setUnconfiguredHidden] = useState(() => {
    try { return sessionStorage.getItem(unconfiguredKey) === 'true' } catch { return false }
  })
  const [diskHidden, setDiskHidden] = useState(false)
  const banners: Banner[] = []
  const abnormal = nonArchivedAccounts.filter(({ auth_status }) => isAccountAlert(auth_status)).sort(compareAccountStatus)
  const account = abnormal[0]
  function accountActions(target: AccountView) {
    return <>
      <Link className="button small" to={target.auth_status === 'session_expired' ? accountCookieLink(target.id) : accountSettingsLink(target.id)}>
        {target.auth_status === 'session_expired' ? '更新 Cookie' : '前往处理'}
      </Link>
      <ProbeButton account={target} compact />
      {target.auth_status === 'verification_required' && <Link className="button small"
        to={withAccountParam('/jobs?category=verification#events', showAccountContext ? target.id : undefined)}>查看事件</Link>}
    </>
  }
  if (account) {
    const labels = account.auth_status === 'verification_required'
      ? { tone: 'danger', icon: ShieldAlert, title: '触发安全验证，自动同步已暂停', text: '请在抖音官方页面完成人工验证，再回到设置恢复同步。' }
      : account.auth_status === 'error'
        ? { tone: 'danger', icon: AlertOctagon, title: '状态异常，自动同步已暂停', text: '请前往账号设置检查登录态。' }
        : { tone: 'warn', icon: KeyRound, title: '登录态已过期，定时同步已暂停', text: '请重新导入 Cookie 并验证。' }
    const name = showAccountContext ? `「${accountLabel(account)}」` : '抖音账号'
    banners.push(abnormal.length === 1 ? {
      ...labels, id: 'account-alert', title: name + labels.title, text: account.auth_status_reason || labels.text, actions: accountActions(account),
    } : {
      ...labels, id: 'account-alerts', title: `${abnormal.length} 个账号同步已暂停，需要人工处理`, text: '',
      actions: <button className="button small" type="button" aria-expanded={showAbnormal}
        onClick={() => setShowAbnormal(!showAbnormal)}>逐个处理 ({abnormal.length}) {showAbnormal ? '▴' : '▾'}</button>,
    })
  }
  if (auth.auth_mode === 'local' && auth.non_loopback_warning && !riskHidden) {
    banners.push({ id: 'network', tone: 'warn', icon: ShieldOff, title: '免登录模式检测到非本机访问',
      text: '若经局域网或反向代理访问，请配置 DY_VAULT_AUTH_MODE=password 和管理员口令。',
      dismiss: () => {
        try { sessionStorage.setItem(riskKey, 'true') } catch { /* The in-memory dismissal still applies. */ }
        setRiskHidden(true)
      } })
  }
  if (!unconfiguredHidden && accounts.data && !nonArchivedAccounts.some(({ auth_status }) => auth_status !== 'unconfigured') && (pathname === '/' || pathname.startsWith('/collections'))) {
    banners.push({ id: 'unconfigured', tone: 'progress', icon: Info, title: '尚未配置抖音账号凭据',
      text: '配置账号即可同步点赞与收藏，也可以直接导入本地文件。',
      actions: <><Link className="button small" to={nonArchivedAccounts.length ? importPath : '/settings?action=new-account'}>配置账号</Link><Link className="button small" to="/import">本地导入</Link></>,
      dismiss: stats.data && stats.data.total_works > 0 ? () => {
        try { sessionStorage.setItem(unconfiguredKey, 'true') } catch { /* The in-memory dismissal still applies. */ }
        setUnconfiguredHidden(true)
      } : undefined })
  }
  const threshold = settings.data ? settings.data.min_free_disk_mb * 1024 ** 2 : undefined
  const disk = stats.data
  if (!diskHidden && threshold !== undefined && disk && Math.min(disk.data_free_bytes, disk.library_free_bytes) < threshold) {
    banners.push({ id: 'disk', tone: 'warn', icon: HardDrive, title: '磁盘剩余空间低于预留阈值',
      text: `/library 剩余 ${formatBytes(disk.library_free_bytes)} · /data 剩余 ${formatBytes(disk.data_free_bytes)}`,
      actions: <Link className="button small" to="/settings#download-settings">查看存储设置</Link>,
      dismiss: () => setDiskHidden(true) })
  }
  if (!banners.length) return null
  return <div className="global-banners">
    {(showAll ? banners : banners.slice(0, 2)).map(({ id, tone, icon: Icon, title, text, actions, dismiss }) =>
      <section className={`global-banner tone-${tone}`} key={id}>
        <Icon size={18} /><div className="global-banner-copy" role="status"><strong>{title}</strong>{text && <p>{text}</p>}</div>
        <div className="row wrap">{actions}{dismiss && <button type="button" className="button small icon-button"
          onClick={dismiss} aria-label={`收起提示 · ${title}`} title="收起提示"><X size={15} /></button>}</div>
        {id === 'account-alerts' && showAbnormal && <ul className="account-alert-list">
          {abnormal.map((target) => <li className="spread wrap" key={target.id}>
            <div className="row wrap"><AccountBadge account={target} label /><span>{accountLabels[target.auth_status]}</span></div>
            <div className="row wrap">{accountActions(target)}</div>
          </li>)}
        </ul>}
      </section>)}
    {banners.length > 2 && <button type="button" className="banner-count button flat small" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
      {showAll ? '收起其余提示' : `还有 ${banners.length - 2} 条提示 ▾`}
    </button>}
  </div>
}

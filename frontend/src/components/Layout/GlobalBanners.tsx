import { AlertOctagon, HardDrive, Info, KeyRound, ShieldAlert, ShieldOff, X } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { formatBytes } from '../../utils/format'
import { ProbeButton } from '../settings/ProbeButton'
import { useVault } from './VaultProvider'

const importPath = '/settings?action=import-cookie'
const riskKey = 'dy_vault_non_loopback_dismissed'
const unconfiguredKey = 'dy_vault_unconfigured_dismissed'
type Banner = { id: string; title: string; text: string; tone: string; icon: typeof Info; actions?: ReactNode; dismiss?: () => void }

export function GlobalBanners() {
  const { account, accounts, auth, stats, settings } = useVault()
  const { pathname } = useLocation()
  const [riskHidden, setRiskHidden] = useState(() => {
    try { return sessionStorage.getItem(riskKey) === 'true' } catch { return false }
  })
  const [unconfiguredHidden, setUnconfiguredHidden] = useState(() => {
    try { return sessionStorage.getItem(unconfiguredKey) === 'true' } catch { return false }
  })
  const [diskHidden, setDiskHidden] = useState(false)
  const banners: Banner[] = []
  const reason = account?.auth_status_reason
  switch (account?.auth_status) {
    case 'verification_required':
      banners.push({ id: 'verification', tone: 'danger', icon: ShieldAlert, title: '抖音触发安全验证，自动同步已暂停',
        text: '已归档作品仍可离线浏览。请在抖音官方页面完成人工验证，再回到设置恢复同步。' + (reason ? ` ${reason}` : ''),
        actions: <><Link className="button small" to="/settings#account">前往恢复</Link><Link className="button small" to="/jobs?category=verification#events">查看事件</Link></> })
      break
    case 'session_expired':
      banners.push({ id: 'expired', tone: 'warn', icon: KeyRound, title: '抖音登录态已过期，定时同步已暂停',
        text: '本地作品仍可离线浏览。请重新导入 Cookie 并验证。',
        actions: <><Link className="button small" to={importPath}>更新 Cookie</Link><ProbeButton compact /></> })
      break
    case 'error':
      banners.push({ id: 'account-error', tone: 'danger', icon: AlertOctagon, title: '账号状态异常',
        text: reason || '请前往账号设置检查登录态。',
        actions: <Link className="button small" to="/settings#account">账号设置</Link> })
      break
  }
  if (auth.auth_mode === 'local' && auth.non_loopback_warning && !riskHidden) {
    banners.push({ id: 'network', tone: 'warn', icon: ShieldOff, title: '免登录模式检测到非本机访问',
      text: '若经局域网或反向代理访问，请配置 DY_VAULT_AUTH_MODE=password 和管理员口令。',
      dismiss: () => {
        try { sessionStorage.setItem(riskKey, 'true') } catch { /* The in-memory dismissal still applies. */ }
        setRiskHidden(true)
      } })
  }
  if (!unconfiguredHidden && accounts.data && (!account || account.auth_status === 'unconfigured') && (pathname === '/' || pathname.startsWith('/collections'))) {
    banners.push({ id: 'unconfigured', tone: 'progress', icon: Info, title: '尚未配置抖音账号凭据',
      text: '配置账号即可同步点赞与收藏，也可以直接导入本地文件。',
      actions: <><Link className="button small" to={importPath}>配置账号</Link><Link className="button small" to="/import">本地导入</Link></>,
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
  return <div className="global-banners" aria-live="polite">
    {banners.slice(0, 2).map(({ id, tone, icon: Icon, title, text, actions, dismiss }) =>
      <section className={`global-banner tone-${tone}`} key={id}>
        <Icon size={18} /><div className="global-banner-copy"><strong>{title}</strong><p>{text}</p></div>
        <div className="row wrap">{actions}{dismiss && <button type="button" className="button small icon-button"
          onClick={dismiss} aria-label={`收起提示 · ${title}`} title="收起提示"><X size={15} /></button>}</div>
      </section>)}
    {banners.length > 2 && <small className="banner-count">还有 {banners.length - 2} 条提示</small>}
  </div>
}

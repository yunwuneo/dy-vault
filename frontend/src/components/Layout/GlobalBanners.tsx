import { AlertOctagon, HardDrive, KeyRound, ShieldAlert, ShieldOff, X } from 'lucide-react'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { accountCookieLink, accountLabel, accountSettingsLink, compareAccountStatus, isAccountAlert } from '../../utils/accounts'
import { formatBytes, formatNumber } from '../../utils/format'
import { useVault } from './VaultProvider'

const riskKey = 'dy_vault_non_loopback_dismissed'
type Banner = {
  id: string; title: string; text?: string; tone: 'warn' | 'danger'; icon: typeof ShieldAlert; action?: ReactNode; dismiss?: () => void
}

export function GlobalBanners() {
  const { nonArchivedAccounts, showAccountContext, auth, stats, settings } = useVault()
  const [showAll, setShowAll] = useState(false)
  const moreId = useId()
  const [riskHidden, setRiskHidden] = useState(() => {
    try { return sessionStorage.getItem(riskKey) === 'true' } catch { return false }
  })
  const [diskHidden, setDiskHidden] = useState(false)
  const banners: Banner[] = nonArchivedAccounts.filter(({ auth_status }) => isAccountAlert(auth_status)).sort(compareAccountStatus).map((account) => {
    const expired = account.auth_status === 'session_expired'
    const verification = account.auth_status === 'verification_required'
    const name = showAccountContext ? accountLabel(account) : '抖音账号'
    return {
      id: `account-${account.id}`,
      tone: expired ? 'warn' : 'danger',
      icon: expired ? KeyRound : verification ? ShieldAlert : AlertOctagon,
      title: expired ? `${name}登录已过期` : verification ? `${name}需要人工验证` : `${name}状态异常`,
      text: verification ? '请在抖音官方页面完成验证后恢复同步。' : '自动同步已暂停。',
      action: <Link className="button small flat" to={expired ? accountCookieLink(account.id) : accountSettingsLink(account.id)}>
        {expired ? '更新 Cookie' : '处理'}
      </Link>,
    }
  })
  if (auth.auth_mode === 'local' && auth.non_loopback_warning && !riskHidden) {
    banners.push({ id: 'network', tone: 'warn', icon: ShieldOff, title: '免登录模式检测到非本机访问',
      text: '通过局域网或反向代理访问时，请启用管理员口令。',
      dismiss: () => {
        try { sessionStorage.setItem(riskKey, 'true') } catch { /* The in-memory dismissal still applies. */ }
        setRiskHidden(true)
      } })
  }
  const threshold = settings.data ? settings.data.min_free_disk_mb * 1024 ** 2 : undefined
  const disk = stats.data
  if (!diskHidden && threshold !== undefined && disk && Math.min(disk.data_free_bytes, disk.library_free_bytes) < threshold) {
    banners.push({ id: 'disk', tone: 'warn', icon: HardDrive, title: '磁盘可用空间低于预留阈值',
      text: `媒体库卷 ${formatBytes(disk.library_free_bytes)} · 数据卷 ${formatBytes(disk.data_free_bytes)}`,
      action: <Link className="button small flat" to="/settings#download-settings">存储设置</Link>,
      dismiss: () => setDiskHidden(true) })
  }
  const [first, ...rest] = banners
  if (!first) return null

  function renderBanner({ id, tone, icon: Icon, title, text, action, dismiss }: Banner, more?: ReactNode) {
    return <section className={`global-banner tone-${tone}`} key={id}>
      <Icon size={17} aria-hidden="true" />
      <div className="global-banner-copy" role="status"><strong>{title}</strong>{text && <p>{text}</p>}</div>
      {(action || dismiss || more) && <div className="global-banner-actions">
        {action}{more}{dismiss && <button type="button" className="button small icon-button flat"
          onClick={dismiss} aria-label={`收起提示 · ${title}`} title="收起提示"><X size={15} /></button>}
      </div>}
    </section>
  }

  return <div className="global-banners">
    {renderBanner(first, rest.length > 0 && <button type="button" className="button flat small banner-count"
      aria-expanded={showAll} aria-controls={moreId} onClick={() => setShowAll(!showAll)}>
      {showAll ? '收起其余提示 ▴' : `另有 ${formatNumber(rest.length)} 条 ▾`}
    </button>)}
    {rest.length > 0 && <div id={moreId} className="global-banners-more" hidden={!showAll}>
      {showAll && rest.map((banner) => renderBanner(banner))}
    </div>}
  </div>
}

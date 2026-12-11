import { AlertOctagon, ArrowRightLeft, HardDrive, KeyRound, ShieldAlert, ShieldOff, TriangleAlert, X } from 'lucide-react'
import { useEffect, useEffectEvent, useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import type { StorageMigrationView } from '../../api/types'
import { useStorageCancellationRequested, useStorageMigrationProgress } from '../../stores/migrationProgressStore'
import { accountCookieLink, accountLabel, accountSettingsLink, compareAccountStatus, isAccountAlert } from '../../utils/accounts'
import { formatBytes, formatNumber } from '../../utils/format'
import { migrationPercent, shortPath } from '../../utils/storage'
import { StoragePath } from '../StoragePath'
import { markStorageResultRead, storageResultIssue, useStorageResultRead } from '../settings/storage/storageState'
import { useVault } from './VaultProvider'

const riskKey = 'dy_vault_non_loopback_dismissed'
type Banner = {
  id: string; title: string; text?: ReactNode; tone: 'warn' | 'danger' | 'progress'; icon: typeof ShieldAlert; action?: ReactNode; dismiss?: () => void
  progress?: number | null; dismissLabel?: string
}

function BannerRow({ banner, more }: { banner: Banner; more?: ReactNode }) {
  const { id, tone, icon: Icon, title, text, action, dismiss, dismissLabel, progress } = banner
  const milestone = progress != null && progress >= 10 ? Math.floor(progress / 10) * 10 : null
  return <section className={`global-banner tone-${tone}`} data-banner={id}>
    <Icon size={17} aria-hidden="true" />
    <div className="global-banner-copy">
      <strong role="status">{title}{progress != null && <span className="tabular-nums" aria-hidden="true"> · {progress}%</span>}</strong>
      {text && <p>{text}</p>}
      {progress !== undefined && <span className="sr-only" aria-live="polite">{milestone !== null && `迁移进度 ${milestone}%`}</span>}
    </div>
    {(action || dismiss || more) && <div className="global-banner-actions">
      {action}{more}{dismiss && (dismissLabel ? <button type="button" className="button small flat" onClick={dismiss}>{dismissLabel}</button>
        : <button type="button" className="button small icon-button flat"
          onClick={dismiss} aria-label={`收起提示 · ${title}`} title="收起提示"><X size={15} /></button>)}
    </div>}
    {progress != null && <span className="global-banner-progress" style={{ transform: `scaleX(${progress / 100})` }} aria-hidden="true" />}
  </section>
}

function MigrationBanner({ banner, more, migration }: { banner: Banner; more?: ReactNode; migration: StorageMigrationView }) {
  const live = useStorageMigrationProgress(migration.id)
  const stopping = useStorageCancellationRequested(migration)
  const cleaning = migration.cleanup_status === 'running'
  const stage = live?.current_stage ?? migration.current_stage
  const percent = migrationPercent(migration, live)
  const [progress, setProgress] = useState(percent)
  const updateProgress = useEffectEvent(() => setProgress(percent))
  useEffect(() => {
    const interval = setInterval(() => updateProgress(), 1000)
    return () => clearInterval(interval)
  }, [])
  return <BannerRow banner={{ ...banner,
    ...(stopping && {
      tone: 'warn',
      title: cleaning ? '正在停止旧目录清理 · 不影响同步与下载' : '正在停止媒体库迁移',
      text: <>完成当前文件后停止。{banner.text}</>,
    }),
    progress: !cleaning && stage === 'copying' && percent !== null ? progress : null,
  }} more={more} />
}

export function GlobalBanners() {
  const { nonArchivedAccounts, showAccountContext, auth, stats, settings, storage, writePause } = useVault()
  const { pathname } = useLocation()
  const [showAll, setShowAll] = useState(false)
  const moreId = useId()
  const [riskHidden, setRiskHidden] = useState(() => {
    try { return sessionStorage.getItem(riskKey) === 'true' } catch { return false }
  })
  const [diskHidden, setDiskHidden] = useState(false)
  const [dismissedStorageBanners, setDismissedStorageBanners] = useState<Set<string>>(() => new Set())
  const archive = storage.data
  const migration = archive?.active_migration
  const latest = archive?.latest_migration
  const resultRead = useStorageResultRead(latest)
  const configuredPath = archive?.configured_path
  const storageUnavailable = writePause?.reason === 'storage_unavailable'
  function dismissed(key: string) {
    if (dismissedStorageBanners.has(key)) return true
    try { return sessionStorage.getItem(key) === 'true' } catch { return false }
  }
  function dismiss(key: string) {
    try { sessionStorage.setItem(key, 'true') } catch { /* The in-memory dismissal still applies. */ }
    setDismissedStorageBanners((current) => new Set(current).add(key))
  }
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
  if (storageUnavailable) {
    const readOnly = writePause.tone === 'warn'
    banners.unshift({ id: 'storage-unavailable', tone: writePause.tone, icon: ShieldAlert, title: writePause.title,
      text: <>{configuredPath && <>路径 <StoragePath path={configuredPath} compact />。</>}
        已暂停同步、下载与导入。{readOnly ? '已有媒体可正常播放，请检查挂载选项与写入权限。' : '请检查硬盘连接与挂载。'}</>,
      action: <Link className="button small flat" to="/settings#storage">排查存储</Link> })
  }
  if (auth.auth_mode === 'local' && auth.non_loopback_warning && !riskHidden) {
    banners.push({ id: 'network', tone: 'warn', icon: ShieldOff, title: '免登录模式检测到非本机访问',
      text: '通过局域网或反向代理访问时，请启用管理员口令。',
      dismiss: () => {
        try { sessionStorage.setItem(riskKey, 'true') } catch { /* The in-memory dismissal still applies. */ }
        setRiskHidden(true)
      } })
  }
  if (migration && !/^\/settings\/?$/i.test(pathname)) {
    const cleaning = migration.cleanup_status === 'running'
    const phase = cleaning ? `_cleanup_${migration.cleanup_started_at}` : ''
    const key = `dy_vault_storage_migration_${migration.id}${phase}_dismissed`
    if (!dismissed(key)) {
      banners.push({ id: 'storage-migration', tone: 'progress', icon: ArrowRightLeft,
        title: cleaning ? '正在清理媒体库旧目录 · 不影响同步与下载'
          : migration.status === 'switching' ? '正在切换媒体库路径' : '正在迁移媒体库',
        text: cleaning ? undefined : archive.health === 'offline' ? '新的同步、下载与导入已暂停。' : '新的同步、下载与导入已暂停，已有视频可正常播放。',
        action: <Link className="button small flat" to="/settings#storage">查看进度</Link>,
        dismiss: () => dismiss(key) })
    }
  }
  const issue = !resultRead && storageResultIssue(latest)
  if (latest && issue) {
    banners.push({ id: 'storage-migration-result', tone: 'warn', icon: TriangleAlert,
      title: issue === 'migration' ? '媒体库迁移未完成' : '媒体库旧目录清理未完成',
      text: issue === 'migration'
        ? archive?.health === 'offline' ? '媒体库仍在使用原路径。' : '媒体库仍在使用原路径，视频可正常播放。'
        : '已切换到新路径，部分旧文件未删除。',
      action: <Link className="button small flat" to="/settings#storage">查看详情</Link>,
      dismissLabel: '知道了', dismiss: () => markStorageResultRead(latest) })
  }
  const threshold = settings.data ? settings.data.min_free_disk_mb * 1024 ** 2 : undefined
  const disk = stats.data
  const libraryFree = archive ? archive.library_disk.free_bytes : disk?.library_free_bytes
  const dataFree = archive?.data.free_bytes ?? disk?.data_free_bytes
  const diskLow = threshold !== undefined && ((dataFree != null && dataFree < threshold)
    || (!storageUnavailable && libraryFree != null && libraryFree < threshold))
  if (!diskHidden && diskLow) {
    const library = configuredPath ? `媒体库（${shortPath(configuredPath, 28)}）` : '媒体库'
    banners.push({ id: 'disk', tone: 'warn', icon: HardDrive, title: '磁盘可用空间低于预留阈值',
      text: archive?.same_filesystem_as_data ? `${library}与数据卷（同一磁盘）剩余 ${formatBytes(libraryFree ?? dataFree)}`
        : `${library}剩余 ${formatBytes(storageUnavailable ? null : libraryFree)} · 数据卷 /data 剩余 ${formatBytes(dataFree)}`,
      action: <Link className="button small flat" to="/settings#storage">存储设置</Link>,
      dismiss: () => setDiskHidden(true) })
  }
  const [first, ...rest] = banners
  if (!first) return null

  function renderBanner(banner: Banner, more?: ReactNode) {
    return banner.id === 'storage-migration' && migration
      ? <MigrationBanner key={`storage-migration-${migration.id}`} banner={banner} more={more} migration={migration} />
      : <BannerRow key={banner.id} banner={banner} more={more} />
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

import { Archive, Bell, FolderOpen, FolderUp, Library, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Search, Settings, ShieldCheck, X } from 'lucide-react'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { MouseEvent, RefObject } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { useCountdown } from '../../hooks/useCountdown'
import { useAction } from '../../hooks/useAction'
import { formatNumber } from '../../utils/format'
import { accountLabels, errorText, statusTone } from '../../utils/labels'
import { editing, enumParam, readPreference, savePreference } from '../../utils/safety'
import { unavailable } from '../works/WorkFilters'
import { availabilityLabels } from '../../utils/labels'
import { Dialog, Brand, Pill, Time } from '../ui'
import { IngestModal } from '../IngestModal'
import { GlobalBanners } from './GlobalBanners'
import { ThemeControl } from './Theme'
import { refreshAfterJob, useVault } from './VaultProvider'

const sidebarPreference = 'dy_vault_sidebar_collapsed'
const isImportPath = (pathname: string) => /^\/import\/?$/i.test(pathname)

function Navigation({ collapsed = false, close, toggle, confirmLeaveImport }: {
  collapsed?: boolean; close?: () => void; toggle?: () => void; confirmLeaveImport: () => boolean
}) {
  const { account, auth, version, collections, stats, currentJob, activeImportStatus, logout, notify } = useVault()
  const { pathname, search } = useLocation()
  const lost = pathname === '/' && unavailable(enumParam(new URLSearchParams(search).get('availability'), { ...availabilityLabels, unavailable: '' }))
  const status = account?.auth_status ?? 'unconfigured'
  const cooldown = useCountdown(Date.parse(account?.cooldown_until ?? '') || 0)
  const count = stats.data
  const logoutAction = useAction()
  const importStatusLabel = activeImportStatus === 'preview_ready' ? '有导入批次待确认' : activeImportStatus ? '有导入批次进行中' : ''
  const items = [
    { to: '/', title: '作品库', icon: Library, active: (pathname === '/' && !lost) || pathname.startsWith('/works/'), extra: count && formatNumber(count.total_works) },
    { to: '/?availability=unavailable', title: '已失效专区', icon: ShieldCheck, active: lost,
      extra: count && count.unavailable_works > 0 && <Pill tone="preserved">{formatNumber(count.unavailable_works)}</Pill> },
    { to: '/collections', title: '收藏夹', icon: FolderOpen, active: pathname === '/collections' || pathname.startsWith('/collections/'), extra: count && formatNumber(count.total_collections) },
    { to: '/import', title: '本地导入', icon: FolderUp, active: isImportPath(pathname),
      extra: activeImportStatus === 'preview_ready'
        ? collapsed ? <span className="status-dot tone-warn import-ready-dot" aria-hidden="true" /> : <Pill tone="warn">待确认</Pill>
        : activeImportStatus && <span className="status-dot pulse" aria-hidden="true" /> },
    { to: '/jobs', title: '同步与任务', icon: RefreshCw, active: pathname === '/jobs',
      extra: currentJob ? <span className="status-dot pulse" aria-label="有任务运行中" />
        : count && count.unacknowledged_events > 0 && <Pill tone="warn">{count.unacknowledged_events}</Pill> },
    { to: '/settings', title: '账号与设置', icon: Settings, active: pathname === '/settings',
      extra: <span className={`status-dot tone-${statusTone(status)}`} title={accountLabels[status]} /> },
  ]
  return <>
    <Link className="sidebar-brand" to="/" onClick={close} aria-label="dy-vault 作品库"><Brand version={version} compact={collapsed} /></Link>
    <nav className="nav-primary" aria-label="主导航">
      {items.map(({ to, title, icon: Icon, active, extra }) => {
        const statusLabel = to === '/import' && importStatusLabel ? ` · ${importStatusLabel}` : ''
        return <Link key={to} to={to} onClick={close} className={active ? 'active' : ''}
          title={collapsed ? `${title}${to === '/import' ? ' (I)' : ''}${statusLabel}` : undefined}
          aria-label={`${title}${statusLabel}`} aria-current={active ? 'page' : undefined}>
          <Icon size={17} /><span>{title}</span>{extra && <small className="nav-extra">{extra}</small>}
        </Link>
      })}
    </nav>
    {!collapsed && !!collections.data?.length && <nav className="nav-collections" aria-label="自定义收藏夹">
      <h2>自定义收藏夹</h2>
      {collections.data.slice(0, 5).map((item) => <Link key={item.id} to={`/collections/${item.id}`} onClick={close}
        title={item.name} className={pathname === `/collections/${item.id}` ? 'active' : ''}>
        {item.state === 'removed_from_source' ? <Archive size={14} /> : <FolderOpen size={14} />}<span className="truncate">{item.name}</span>
      </Link>)}
      {collections.data.length > 5 && <Link to="/collections" onClick={close}>查看全部 →</Link>}
    </nav>}
    <div className="sidebar-foot">
      <Link className="account-link" to="/settings#account" onClick={close} title={`${account?.label ?? '未配置账号'} · ${accountLabels[status]}`}>
        <span className={`status-dot tone-${statusTone(status)}`} />
        {!collapsed && <span className="stack tight"><strong className="truncate">{account?.label || '未配置账号'}</strong>
          <small>{accountLabels[status]}{cooldown > 0 &&
            <> · 冷却至 <Time value={account?.cooldown_until} /></>}</small></span>}
      </Link>
      <div className="sidebar-tools">
        {toggle && <button className="button icon-button flat" type="button" onClick={toggle} title="折叠或展开侧栏 ([)" aria-label={collapsed ? '展开侧栏' : '折叠侧栏'}>
          {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button>}
        {auth.auth_mode === 'password' && <button className="button icon-button flat" type="button" title="退出登录" aria-label="退出登录" disabled={logoutAction.pending}
          onClick={() => {
            if (!confirmLeaveImport()) return
            void logoutAction.run(async () => {
              try { await logout() } catch { notify('退出失败，请重试。', 'danger') }
            })
          }}><LogOut size={17} /></button>}
      </div>
    </div>
  </>
}

function GlobalSearch({ field, confirmLeaveImport }: { field: RefObject<HTMLInputElement | null>; confirmLeaveImport: () => boolean }) {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const params = new URLSearchParams(search)
  const inLibrary = pathname === '/' || /^\/collections\/[^/]+\/?$/.test(pathname)
  const current = inLibrary ? params.get('q') ?? '' : ''
  const base = pathname + '?' + current
  const [draft, setDraft] = useState<{ base: string; value: string }>()
  const value = draft?.base === base ? draft.value : current
  function searchFor(query: string) {
    const next = new URLSearchParams(inLibrary ? search : '')
    const trimmed = query.trim()
    if (inLibrary && trimmed === current) return
    if (!inLibrary && !confirmLeaveImport()) return
    next.delete('page')
    next.delete('work')
    if (trimmed) next.set('q', trimmed)
    else next.delete('q')
    void navigate({ pathname: inLibrary ? pathname : '/', search: next.toString() }, { replace: inLibrary })
  }
  const commit = useEffectEvent(searchFor)
  useEffect(() => {
    if (!inLibrary || value.trim() === current) return
    const timer = setTimeout(() => commit(value), 280)
    return () => clearTimeout(timer)
  }, [inLibrary, current, value, pathname])
  const clear = () => {
    setDraft({ base, value: '' })
    if (inLibrary) searchFor('')
  }
  return <form className="search-box global-search" role="search" onSubmit={(event) => { event.preventDefault(); searchFor(value) }}>
    <Search size={16} />
    <input ref={field} type="search" maxLength={256} value={value} onChange={(event) => setDraft({ base, value: event.target.value })}
      aria-label="全局作品搜索" placeholder="搜索文案、作者、话题、BGM 或 aweme_id…"
      onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); clear(); event.currentTarget.blur() } }} />
    {value ? <button type="button" className="search-clear" aria-label="清空搜索" onClick={() => { clear(); field.current?.focus() }}><X size={15} /></button>
      : <kbd>/</kbd>}
  </form>
}

function SyncStatus() {
  const { account, currentJob, listJob, stats, downloadCount, updateJob, notify } = useVault()
  const action = useAction()
  const count = downloadCount.data ?? 0
  const title = account?.auth_status !== 'active' ? '账号就绪后可同步' : listJob ? '已有列表同步任务' : '立即执行增量同步'
  const label = count ? `下载中 · ${count} 个任务` : currentJob ? (currentJob.status === 'queued' ? '同步任务已入队'
    : currentJob.pages_fetched ? `同步中 · 第 ${currentJob.pages_fetched} 页` : '同步中') : null
  return <div className="sync-status">
    <Link to="/jobs" title={label ?? '前往同步与任务'}>{label ? <><i className="status-dot pulse" />{label}</>
      : stats.data?.last_sync_at ? <>上次同步 <Time value={stats.data.last_sync_at} mode="relative" /></> : '尚未同步'}</Link>
    <button className="button icon-button flat" disabled={account?.auth_status !== 'active' || Boolean(listJob) || action.pending}
      type="button" aria-label="立即执行增量同步" title={title} onClick={() => void action.run(async () => {
        if (!account) return
        try {
          const job = await api.trigger({ account_id: account.id, scope: 'all', mode: 'incremental', collection_id: null })
          updateJob(job)
          notify(`同步任务 #${job.id} 已入队`)
        } catch (error) {
          notify(error instanceof ApiError ? errorText(error.code, error.message) : '同步提交失败，请稍后重试。', 'warn')
        } finally { refreshAfterJob() }
      })}><RefreshCw size={15} /></button>
  </div>
}

export function AppShell() {
  const { stream, stats, importUploading } = useVault()
  const location = useLocation()
  const navigate = useNavigate()
  const [collapsed, setCollapsed] = useState(() => readPreference(sidebarPreference) === 'true' || (readPreference(sidebarPreference) === null && matchMedia('(min-width: 768px) and (max-width: 1199px)').matches))
  const [drawerKey, setDrawerKey] = useState<string>()
  const [ingest, setIngest] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const drawer = drawerKey === location.key
  const alerts = stats.data?.unacknowledged_events ?? 0
  const uploadingHere = importUploading && isImportPath(location.pathname)
  const confirmLeaveImport = () => !uploadingHere || window.confirm('上传尚未结束。离开本地导入会中断上传，确定离开吗？')
  function guardNavigation(event: MouseEvent<HTMLDivElement>) {
    if (!uploadingHere || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null
    if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download') || link.origin !== window.location.origin) return
    if (!isImportPath(link.pathname) && !confirmLeaveImport()) {
      event.preventDefault()
      event.stopPropagation()
    }
  }
  const openIngest = () => setIngest(true)
  const toggle = () => {
    savePreference(sidebarPreference, String(!collapsed))
    setCollapsed(!collapsed)
  }
  const shortcuts = useEffectEvent((event: KeyboardEvent) => {
    if (document.querySelector('dialog[open]')) return
    const key = event.key.toLowerCase()
    if (key === 'k' && (event.ctrlKey || event.metaKey) && !event.altKey) {
      event.preventDefault(); field.current?.focus(); return
    }
    if (event.ctrlKey || event.metaKey || event.altKey || editing(event.target)) return
    if (key === '/') { event.preventDefault(); field.current?.focus() }
    if (key === 'i' && !isImportPath(location.pathname)) { event.preventDefault(); void navigate('/import') }
    if (key === 'n') { event.preventDefault(); openIngest() }
    if (key === '[' && matchMedia('(min-width: 768px)').matches) { event.preventDefault(); toggle() }
  })
  useEffect(() => {
    const listener = (event: KeyboardEvent) => shortcuts(event)
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [])
  useEffect(() => {
    if (!location.hash) return
    const target = location.hash.slice(1)
    document.getElementById(target)?.scrollIntoView()
  }, [location])

  const streamLabel = { connecting: '正在连接实时更新', connected: '实时连接正常', reconnecting: '实时连接重连中…', fallback: '已降级定时刷新' }[stream.status]
  return <div className={`app-shell ${collapsed ? 'sidebar-collapsed' : ''}`} onClickCapture={guardNavigation}>
    <aside className="sidebar"><Navigation collapsed={collapsed} toggle={toggle} confirmLeaveImport={confirmLeaveImport} /></aside>
    {drawer && <Dialog title="导航" className="nav-drawer drawer" onClose={() => setDrawerKey(undefined)}>
      <Navigation close={() => setDrawerKey(undefined)} confirmLeaveImport={confirmLeaveImport} />
    </Dialog>}
    <div className="app-workspace">
      <header className="topbar">
        <button className="button icon-button mobile-nav-button" type="button" aria-label="打开导航" aria-haspopup="dialog"
          aria-expanded={drawer} onClick={() => setDrawerKey(location.key)}><Menu size={19} /></button>
        <GlobalSearch field={field} confirmLeaveImport={confirmLeaveImport} />
        <div className="topbar-actions">
          {stream.status === 'reconnecting' || stream.status === 'fallback'
            ? <button className="pill tone-warn stream-state" onClick={stream.reconnect} title={`${streamLabel} · 点击重连`} aria-label={`${streamLabel}，点击重连`}><i className="status-dot" /><span>{streamLabel}</span></button>
            : <span className={`stream-indicator status-dot tone-${stream.status === 'connected' ? 'ok' : 'neutral'}`} aria-label={streamLabel} title={streamLabel} />}
          <SyncStatus />
          <Link className="button icon-button alert-link" to="/jobs?unacknowledged_only=true#events" title={`系统事件 · ${alerts} 条未读告警`} aria-label={`系统事件，${alerts} 条未读告警`}>
            <Bell size={17} />{alerts > 0 && <span>{alerts > 99 ? '99+' : alerts}</span>}</Link>
          <ThemeControl />
          <button className="button primary ingest-launch" type="button" onClick={openIngest} title="单链归档 (N)" aria-label="单链归档" aria-haspopup="dialog">
            <Plus size={17} /><span>单链归档</span></button>
        </div>
      </header>
      <GlobalBanners />
      <main className="app-main"><Outlet context={openIngest} /></main>
      <nav className="bottom-nav" aria-label="快捷导航">
        {[
          { to: '/', label: '作品库', icon: Library, active: location.pathname === '/' || location.pathname.startsWith('/works/') },
          { to: '/collections', label: '收藏夹', icon: FolderOpen, active: location.pathname.startsWith('/collections') },
          { to: '/jobs', label: '任务', icon: RefreshCw, active: location.pathname === '/jobs' },
          { to: '/settings', label: '设置', icon: Settings, active: location.pathname === '/settings' },
        ].map(({ to, label, icon: Icon, active }) => <Link to={to} key={to} aria-current={active ? 'page' : undefined}>
          <Icon size={17} /><span>{label}</span>
        </Link>)}
      </nav>
    </div>
    {ingest && <IngestModal onClose={() => setIngest(false)} />}
  </div>
}

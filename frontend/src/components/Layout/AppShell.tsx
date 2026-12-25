import { Archive, Bell, CircleUserRound, FolderOpen, FolderUp, Home, LayoutDashboard, Library, LogOut, Menu, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Search, Settings, ShieldCheck, User, X } from 'lucide-react'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import type { MouseEvent, RefObject } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useCountdown } from '../../hooks/useCountdown'
import { useAction } from '../../hooks/useAction'
import { formatNumber } from '../../utils/format'
import { accountLabels, availabilityLabels, statusTone } from '../../utils/labels'
import { editing, enumParam, readPreference, savePreference } from '../../utils/safety'
import { unavailable } from '../works/WorkFilters'
import { Dialog, Brand, ErrorNotice, Time } from '../ui'
import { IngestModal } from '../IngestModal'
import { accountLabel, accountSettingsLink, isAccountAlert, withAccountParam, worstAccountStatus } from '../../utils/accounts'
import { useAccountScope } from '../../hooks/useAccountScope'
import { AccountBadge } from '../AccountBadge'
import { UnknownAccountNotice } from '../AccountSelect'
import { AccountSwitcher } from '../AccountSwitcher'
import { SyncMenu } from '../SyncMenu'
import { GlobalBanners } from './GlobalBanners'
import { ShellProvider } from './ShellContext'
import { ThemeControl } from './Theme'
import { useVault } from './VaultProvider'

const sidebarPreference = 'dy_vault_sidebar_collapsed'
const isImportPath = (pathname: string) => /^\/import\/?$/i.test(pathname)

function Navigation({ collapsed = false, close, toggle, confirmLeaveImport }: {
  collapsed?: boolean; close?: () => void; toggle?: () => void; confirmLeaveImport: () => boolean
}) {
  const { nonArchivedAccounts, selectedAccountId, selectedAccount, showAccountContext, accountMap, runningSyncAccounts, auth, version,
    collections, stats, currentJob, activeImportStatus, logout, notify } = useVault()
  const soleAccount = nonArchivedAccounts.length === 1 ? nonArchivedAccounts[0] : undefined
  const scoped = (to: string) => withAccountParam(to, selectedAccountId)
  const { pathname, search } = useLocation()
  const lost = pathname === '/' && unavailable(enumParam(new URLSearchParams(search).get('availability'), { ...availabilityLabels, unavailable: '' }))
  const status = worstAccountStatus(nonArchivedAccounts)
  const count = stats.data
  const overviewAlert = (!selectedAccount?.is_archived && isAccountAlert(selectedAccount?.auth_status ?? status)) ||
    Boolean(count?.unacknowledged_events || count?.pending_retry_downloads || count?.by_archive_status.failed)
  const cooldown = useCountdown(Date.parse(soleAccount?.cooldown_until ?? '') || 0)
  const logoutAction = useAction()
  const importStatusLabel = activeImportStatus === 'preview_ready' ? '有导入批次待确认' : activeImportStatus ? '有导入批次进行中' : ''
  const items = [
    { to: '/feed', title: '首页', icon: Home, active: pathname === '/feed', extra: undefined },
    { to: '/dashboard', title: '概览', icon: LayoutDashboard, active: pathname === '/dashboard',
      extra: overviewAlert && <span className="status-dot tone-warn" role="img" aria-label="有事项待关注" /> },
    { to: '/', title: '作品库', icon: Library, active: (pathname === '/' && !lost) || pathname.startsWith('/works/'), extra: count && formatNumber(count.total_works) },
    { to: '/?availability=unavailable', title: '已失效', icon: ShieldCheck, active: lost,
      extra: count && count.unavailable_works > 0 && formatNumber(count.unavailable_works) },
    { to: '/collections', title: '收藏夹', icon: FolderOpen, active: pathname === '/collections' || pathname.startsWith('/collections/'), extra: count && formatNumber(count.total_collections) },
    { to: '/creators', title: '博主', icon: CircleUserRound, active: pathname === '/creators' || pathname.startsWith('/creators/') || pathname.startsWith('/authors/'),
      extra: count && count.total_creators > 0 && formatNumber(count.total_creators) },
    { to: '/import', title: '本地导入', icon: FolderUp, active: isImportPath(pathname),
      extra: activeImportStatus === 'preview_ready'
        ? <span className="status-dot tone-warn" aria-hidden="true" />
        : activeImportStatus && <span className="status-dot tone-progress" aria-hidden="true" /> },
    { to: '/jobs', title: '同步任务', icon: RefreshCw, active: pathname === '/jobs',
      extra: selectedAccountId === undefined && runningSyncAccounts > 1 ? formatNumber(runningSyncAccounts)
        : currentJob ? <span className="status-dot tone-progress" aria-label="有任务进行中" role="img" />
          : count && count.unacknowledged_events > 0 && formatNumber(count.unacknowledged_events) },
    { to: '/settings', title: '设置', icon: Settings, active: pathname === '/settings',
      extra: status !== 'active' && <span className={`status-dot tone-${statusTone(status)}`} title={accountLabels[status]} /> },
  ]
  return <>
    <Link className="sidebar-brand" to={scoped('/dashboard')} onClick={close} aria-label="dy-vault 概览"><Brand version={version} compact={collapsed} /></Link>
    {showAccountContext && <AccountSwitcher collapsed={collapsed} inline={Boolean(close)} close={close} confirmLeaveImport={confirmLeaveImport} />}
    <nav className="nav-primary" aria-label="主导航">
      {items.map(({ to, title, icon: Icon, active, extra }) => {
        const statusLabel = to === '/import' && importStatusLabel ? ` · ${importStatusLabel}`
          : to === '/dashboard' && overviewAlert ? ' · 有事项待关注' : ''
        return <Link key={to} to={to === '/settings' || to === '/import' ? to : scoped(to)} onClick={() => {
          close?.()
          if (to === '/feed' && active) {
            window.dispatchEvent(new CustomEvent('dy-vault:feed-reshuffle'))
          }
        }} className={active ? 'active' : ''}
          title={collapsed ? `${title}${to === '/import' ? ' (I)' : to === '/creators' ? ' (C)' : ''}${statusLabel}` : undefined}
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
        {showAccountContext && selectedAccountId === undefined && <AccountBadge account={accountMap.get(item.account_id) ?? {
          id: item.account_id, label: item.account_label, nickname: item.account_nickname, archived_at: item.account_archived_at,
        }} />}
      </Link>)}
      {collections.data.length > 5 && <Link to={scoped('/collections')} onClick={close}>查看全部 →</Link>}
    </nav>}
    <div className="sidebar-foot">
      {!showAccountContext && <div className="account-foot-row">
        <Link className="account-link" to={soleAccount ? accountSettingsLink(soleAccount.id) : '/settings?action=new-account'}
          onClick={close} title={`${soleAccount ? accountLabel(soleAccount) : '未配置账号'} · ${accountLabels[status]}`}>
          {status !== 'active' && <span className={`status-dot tone-${statusTone(status)}`} />}
          {collapsed && status === 'active' && <Settings size={16} />}
          {!collapsed && <span className="stack tight"><strong className="truncate">{soleAccount ? accountLabel(soleAccount) : '未配置账号'}</strong>
            <small>{accountLabels[status]}{cooldown > 0 && <> · 冷却至 <Time value={soleAccount?.cooldown_until} /></>}</small></span>}
        </Link>
        {soleAccount && <Link className="button icon-button flat" to="/settings?action=new-account"
          title="新增抖音账号" aria-label="新增抖音账号" onClick={close}><Plus size={15} /></Link>}
      </div>}
      <div className="sidebar-tools">
        <ThemeControl group={!collapsed} flat />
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
  const { selectedAccountId } = useVault()
  const params = new URLSearchParams(search)
  const inLibrary = pathname === '/' || /^\/(?:collections|creators)\/[^/]+\/?$/.test(pathname)
  const current = inLibrary ? params.get('q') ?? '' : ''
  const base = pathname + '?' + current + ':' + (selectedAccountId ?? '')
  const [draft, setDraft] = useState<{ base: string; value: string }>()
  const value = draft?.base === base ? draft.value : current
  function searchFor(query: string) {
    const next = new URLSearchParams(inLibrary ? search : '')
    const trimmed = query.trim()
    if (inLibrary && trimmed === current) return
    if (!inLibrary && !confirmLeaveImport()) return
    if (!inLibrary && selectedAccountId !== undefined) next.set('account_id', String(selectedAccountId))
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
  }, [inLibrary, current, value, pathname, selectedAccountId])
  const clear = () => {
    setDraft({ base, value: '' })
    if (inLibrary) searchFor('')
  }
  return <form className="search-box global-search glass-pill" role="search" onSubmit={(event) => { event.preventDefault(); searchFor(value) }}>
    <Search size={16} />
    <input ref={field} type="search" maxLength={256} value={value} onChange={(event) => setDraft({ base, value: event.target.value })}
      aria-label="全局作品搜索" placeholder="搜索文案、作者、话题或编号…"
      onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); clear(); event.currentTarget.blur() } }} />
    {value ? <button type="button" className="search-clear" aria-label="清空搜索" onClick={() => { clear(); field.current?.focus() }}><X size={15} /></button>
      : <kbd>/</kbd>}
  </form>
}

function SyncStatus() {
  const { currentJob, runningSyncAccounts, stats, downloadCount, selectedAccountId } = useVault()
  const count = downloadCount.data ?? 0
  const label = runningSyncAccounts > 1 ? `${runningSyncAccounts} 个账号同步中` : count ? `下载中 · ${count} 个任务` : currentJob ? (currentJob.status === 'queued' ? '同步任务已入队'
    : currentJob.pages_fetched ? `同步中 · 第 ${currentJob.pages_fetched} 页` : '同步中') : null
  return <div className="sync-status glass-pill">
    <Link to={withAccountParam('/jobs', selectedAccountId)} title={label ?? '前往同步任务'}>{label ? <><i className="status-dot tone-progress" />{label}</>
      : stats.data?.last_sync_at ? <Time value={stats.data.last_sync_at} mode="relative" /> : '尚未同步'}</Link>
    <SyncMenu quick />
  </div>
}

export function AppShell() {
  const { stream, stats, importUploading, accounts } = useVault()
  const { selectedAccount, selectedAccountId, setAccountScope } = useAccountScope()
  const accountScopeReady = selectedAccountId === undefined || selectedAccount !== undefined
  const scoped = (to: string) => withAccountParam(to, selectedAccountId)
  const location = useLocation()
  const navigate = useNavigate()
  const [collapsed, setCollapsed] = useState(() => readPreference(sidebarPreference) === 'true' || (readPreference(sidebarPreference) === null && matchMedia('(min-width: 768px) and (max-width: 1199px)').matches))
  const [drawerKey, setDrawerKey] = useState<string>()
  const [ingest, setIngest] = useState<string | null>(null)
  const [clearScreen, setClearScreen] = useState(false)
  const [overlayOpen, setOverlayOpen] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const drawer = drawerKey === location.key
  const openDrawer = useCallback(() => setDrawerKey(location.key), [location.key])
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
  const openIngest = useCallback((text?: unknown) => setIngest(typeof text === 'string' ? text : ''), [])
  const toggle = () => {
    savePreference(sidebarPreference, String(!collapsed))
    setCollapsed(!collapsed)
  }
  const isFeedRoute = /^\/feed\/?$/i.test(location.pathname)
  const shortcuts = useEffectEvent((event: KeyboardEvent) => {
    if (isFeedRoute || overlayOpen || document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]')) return
    const key = event.key.toLowerCase()
    if (key === 'k' && (event.ctrlKey || event.metaKey) && !event.altKey) {
      event.preventDefault(); field.current?.focus(); return
    }
    if (event.ctrlKey || event.metaKey || event.altKey || editing(event.target)) return
    if (key === '/') { event.preventDefault(); field.current?.focus() }
    if (key === 'i' && !isImportPath(location.pathname)) { event.preventDefault(); void navigate('/import') }
    if (key === 'c' && location.pathname !== '/creators' && confirmLeaveImport()) { event.preventDefault(); void navigate(scoped('/creators')) }
    if (key === 'n') { event.preventDefault(); openIngest() }
    if (key === '[' && matchMedia('(min-width: 768px)').matches) { event.preventDefault(); toggle() }
  })
  useEffect(() => {
    const listener = (event: KeyboardEvent) => shortcuts(event)
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [])
  useEffect(() => {
    if (!location.hash || !accountScopeReady || /^\/jobs\/?$/i.test(location.pathname)) return
    const target = location.hash.slice(1)
    document.getElementById(target)?.scrollIntoView()
  }, [location, accountScopeReady])

  const streamInterrupted = stream.status === 'reconnecting' || stream.status === 'fallback'
  const isHomeRoute = location.pathname === '/'
  const showAccountStrip = Boolean(selectedAccount && !isFeedRoute && !isHomeRoute)
  const isProfileHome = isHomeRoute
    || /^\/authors\/[^/]+\/?$/i.test(location.pathname)
    || /^\/creators\/[^/]+\/?$/i.test(location.pathname)
    || /^\/search\/?$/i.test(location.pathname)
  return <ShellProvider value={{ clearScreen, setClearScreen, overlayOpen, setOverlayOpen, openDrawer, openIngest }}>
  <div
    className={`app-shell ${collapsed ? 'sidebar-collapsed' : ''}`}
    data-immersive={isFeedRoute ? 'true' : undefined}
    data-profile-home={isProfileHome ? 'true' : undefined}
    data-account-scoped={showAccountStrip ? 'true' : undefined}
    data-clear-screen={clearScreen ? 'true' : undefined}
    data-overlay-open={overlayOpen ? 'true' : undefined}
    onClickCapture={guardNavigation}
  >
    <aside className="sidebar"><Navigation collapsed={collapsed} toggle={toggle} confirmLeaveImport={confirmLeaveImport} /></aside>
    {drawer && <Dialog title="工作台" className="nav-drawer drawer" onClose={() => setDrawerKey(undefined)}>
      <Navigation close={() => setDrawerKey(undefined)} confirmLeaveImport={confirmLeaveImport} />
    </Dialog>}
    <div className="app-workspace">
      <header className="topbar">
        <button className="button icon-button mobile-nav-button" type="button" aria-label="打开导航" aria-haspopup="dialog"
          aria-expanded={drawer} onClick={() => setDrawerKey(location.key)}><Menu size={19} /></button>
        <GlobalSearch field={field} confirmLeaveImport={confirmLeaveImport} />
        <div className="topbar-actions">
          <div className="topbar-sync">
            {streamInterrupted && <button type="button" className="pill tone-warn stream-state" onClick={stream.reconnect}
              title="连接中断 · 重连" aria-label="连接中断，点击重连"><i className="status-dot" /><span>连接中断 · 重连</span></button>}
            <SyncStatus />
          </div>
          <Link className="button icon-button alert-link glass-pill" to={scoped('/jobs?unacknowledged_only=true#events')} title={`系统事件 · ${alerts} 条未读告警`} aria-label={`系统事件，${alerts} 条未读告警`}>
            <Bell size={17} />{alerts > 0 && <span>{alerts > 99 ? '99+' : alerts}</span>}</Link>
          <button className="button cta ingest-launch" type="button" onClick={() => openIngest()} title="单链归档 (N)" aria-label="单链归档" aria-haspopup="dialog">
            <Plus size={17} /><span>单链归档</span></button>
        </div>
      </header>
      <GlobalBanners />
      <main className="app-main">
        {showAccountStrip && selectedAccount && <div className="account-scope-strip">
          <span>视角：</span><AccountBadge account={selectedAccount} label />
          <button type="button" className="text-button" onClick={() => setDrawerKey(location.key)}>切换</button>
          <button type="button" className="text-button" onClick={() => setAccountScope(undefined, confirmLeaveImport)}><X size={13} />全部</button>
        </div>}
        {!isFeedRoute && <UnknownAccountNotice confirmLeaveImport={confirmLeaveImport} />}
        {!isFeedRoute && selectedAccountId !== undefined && !selectedAccount && <ErrorNotice error={accounts.error} retry={accounts.reload} />}
        <Outlet context={openIngest} />
      </main>
      <nav className="bottom-nav" aria-label="快捷导航">
        {[
          { to: '/feed', label: '首页', icon: Home, active: isFeedRoute },
          { to: '/creators', label: '博主', icon: CircleUserRound, active: location.pathname.startsWith('/creators') || location.pathname.startsWith('/authors/') },
          { to: '/', label: '我的', icon: User, active: location.pathname === '/' || location.pathname.startsWith('/works/') },
          { to: '/search', label: '搜索', icon: Search, active: location.pathname.startsWith('/search') },
        ].map(({ to, label, icon: Icon, active }) => <Link to={scoped(to)} key={to} aria-current={active ? 'page' : undefined}
          onClick={() => {
            if (to === '/feed' && active) {
              window.dispatchEvent(new CustomEvent('dy-vault:feed-reshuffle'))
            }
          }}>
          <Icon size={20} strokeWidth={active ? 2.1 : 1.7} /><span>{label}</span>
        </Link>)}
      </nav>
    </div>
    {ingest !== null && <IngestModal initialText={ingest} onClose={() => setIngest(null)} />}
  </div>
  </ShellProvider>
}

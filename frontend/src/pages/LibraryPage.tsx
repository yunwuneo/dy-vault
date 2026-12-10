import { Archive } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { WorksQuery } from '../api/types'
import { AccountBadge } from '../components/AccountBadge'
import { AccountScopeSelect } from '../components/AccountSelect'
import { accountLabel, withAccountParam } from '../utils/accounts'
import { useVault } from '../components/Layout/VaultProvider'
import { SyncMenu } from '../components/SyncMenu'
import { EmptyState, ErrorNotice, Pagination, SkeletonGrid, Time } from '../components/ui'
import { WorkCard } from '../components/works/WorkCard'
import { WorkDetailModal } from '../components/works/WorkDetail'
import { unavailable, WorkFilterBar } from '../components/works/WorkFilters'
import { useResource } from '../hooks/useResource'
import { invalidateSoon, onStream } from '../stores/updates'
import { formatBytes, formatNumber } from '../utils/format'
import { archiveLabels, availabilityLabels, codecLabels, sortLabels, sourceLabels, workLabels } from '../utils/labels'
import { enumParam, positiveId, readPreference, savePreference } from '../utils/safety'

const pageSizeKey = 'dy_vault_page_size'
function validDate(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined
  const date = new Date(value)
  return !Number.isNaN(date.valueOf()) && date.toISOString().startsWith(value) ? value : undefined
}

export function LibraryPage() {
  const openIngest = useOutletContext<() => void>()
  const { collectionId: routeId } = useParams()
  const collectionId = positiveId(routeId)
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const { activeAccounts, nonArchivedAccounts, selectedAccountId, selectedAccount, isUnknownAccount, allAccounts, accounts, stats, collections, notify } = useVault()
  const scoped = (to: string) => withAccountParam(to, selectedAccountId)
  const localTrap = selectedAccountId !== undefined && params.get('source') === 'local_import'
  const missingScope = selectedAccountId !== undefined && !selectedAccount
  const grid = useRef<HTMLDivElement>(null)
  const heading = useId()
  const page = positiveId(params.get('page')) ?? 1
  const pageSize = Math.min(100, positiveId(params.get('page_size')) ?? positiveId(readPreference(pageSizeKey)) ?? 24)
  const workId = positiveId(params.get('work'))
  const source = enumParam(params.get('source'), sourceLabels)
  const availability = enumParam(params.get('availability'), { ...availabilityLabels, unavailable: '' })
  const order = enumParam(params.get('sort'), sortLabels)
  const needsOrderAccount = !collectionId && selectedAccountId === undefined && allAccounts.length > 1
  const sourceOrderAllowed = !needsOrderAccount && source !== 'local_import' && Boolean(collectionId) !== Boolean(source)
  const defaultSort = unavailable(availability) ? 'disappeared_desc' : collectionId && !source ? 'source_order' : 'first_seen_desc'
  const sort = order === 'source_order' && !sourceOrderAllowed ? defaultSort : order ?? defaultSort
  const dateFrom = validDate(params.get('published_from'))
  const dateTo = validDate(params.get('published_to'))
  const badDates = Boolean(dateFrom && dateTo && dateFrom > dateTo)
  const query: WorksQuery = {
    page, page_size: pageSize, collection_id: collectionId, account_id: selectedAccountId, source, sort, availability,
    q: params.get('q')?.trim().slice(0, 256) || undefined,
    archive_status: enumParam(params.get('archive_status'), archiveLabels),
    codec: enumParam(params.get('codec'), codecLabels),
    work_type: enumParam(params.get('work_type'), workLabels),
    author_sec_uid: params.get('author_sec_uid')?.slice(0, 256) || undefined,
    include_removed_relations: params.get('include_removed_relations') === 'false' ? false : undefined,
    published_from: dateFrom ? new Date(`${dateFrom}T00:00:00`).toISOString() : undefined,
    published_to: dateTo ? new Date(`${dateTo}T23:59:59.999`).toISOString() : undefined,
  }
  const queryKey = JSON.stringify(query)
  const results = useResource(badDates || localTrap || missingScope || (routeId && !collectionId) || (sort === 'source_order' && !collectionId && !accounts.data) ? null : queryKey, (signal) => api.works(query, signal), 'library')
  const collectionResult = useResource(collectionId ? String(collectionId) : null, (signal) => api.collection(collectionId!, signal), 'collections')
  const collection = collectionResult.data ?? collections.data?.find((item) => item.id === collectionId)
  const unavailableTotal = collection?.unavailable_works
  const retained = useResource(!localTrap && collectionId && unavailableTotal ? `retained:${collectionId ?? 'all'}:${selectedAccountId ?? 'all'}:${unavailableTotal}` : null, async (signal) => {
    const [complete, partial] = await Promise.all([
      api.works({ collection_id: collectionId, account_id: selectedAccountId, availability: 'unavailable', archive_status: 'archived', page_size: 1 }, signal),
      api.works({ collection_id: collectionId, account_id: selectedAccountId, availability: 'unavailable', archive_status: 'partial', page_size: 1 }, signal),
    ])
    return complete.total + partial.total
  }, 'stats')
  const [incoming, setIncoming] = useState<{ key: string; ids: number[] }>()
  const count = incoming?.key === queryKey ? incoming.ids.length : 0
  useEffect(() => onStream('work.archived', ({ work_id }) => {
    if (selectedAccountId !== undefined || collectionId || (page === 1 && window.scrollY <= 300)) invalidateSoon('library')
    else setIncoming((previous) => {
      const ids = previous?.key === queryKey ? previous.ids : []
      return ids.includes(work_id) ? previous : { key: queryKey, ids: [...ids, work_id] }
    })
  }), [page, queryKey, selectedAccountId, collectionId])
  const works = results.data?.items ?? []
  const currentIndex = works.findIndex((work) => work.id === workId)
  const change = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params)
    next.delete('page')
    if (changes.source === 'local_import' && selectedAccountId !== undefined) {
      next.delete('account_id')
      if (next.get('sort') === 'source_order') next.delete('sort')
      notify('已切换至全部账号视角，显示本地导入作品。', 'neutral')
    }
    for (const [key, value] of Object.entries(changes)) {
      if (value === undefined) next.delete(key)
      else next.set(key, value)
    }
    setIncoming(undefined)
    void setParams(next, { replace: true, preventScrollReset: true })
  }
  const clear = () => {
    setIncoming(undefined)
    void setParams(selectedAccountId === undefined ? {} : { account_id: String(selectedAccountId) }, { replace: true })
  }
  const searchForWork = (id: number) => {
    const next = new URLSearchParams(params)
    next.set('work', String(id))
    return next
  }
  const hideWork = () => {
    if (location.state?.workOverlay) { void navigate(-1); return }
    const next = new URLSearchParams(params)
    next.delete('work')
    void setParams(next, { replace: true })
  }
  function goToPage(value: number) {
    const next = new URLSearchParams(params)
    if (value === 1) next.delete('page')
    else next.set('page', String(value))
    setIncoming(undefined)
    void setParams(next)
    grid.current?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
  }
  const hasFilters = [...params.keys()].some((key) => !['account_id', 'work', 'availability', 'page_size', 'page', 'sort'].includes(key))
  const hasLocalImportFilters = Boolean(availability || query.q || query.work_type || query.codec || query.archive_status
    || query.author_sec_uid || query.published_from || query.published_to || query.include_removed_relations === false)
  const statusCounts = stats.data?.by_archive_status
  const processing = (['pending', 'downloading', 'partial'] as const).filter((status) => (statusCounts?.[status] ?? 0) > 0)
  const activeCount = processing.reduce((total, status) => total + (statusCounts?.[status] ?? 0), 0)
  const failedCount = statusCounts?.failed ?? 0
  const freeSpace = stats.data ? `/library 剩余 ${formatBytes(stats.data.library_free_bytes)} · /data 剩余 ${formatBytes(stats.data.data_free_bytes)}` : undefined
  const lost = unavailable(availability)
  const invalidCollection = Boolean(routeId && !collectionId)
  const needsNewAccount = nonArchivedAccounts.length === 0 && selectedAccountId === undefined
  return <section className="page library-page" aria-labelledby={heading}>
    {routeId && <div className="breadcrumbs"><Link to={withAccountParam('/collections', collection?.account_id && allAccounts.length > 1 ? collection.account_id : undefined)}>收藏夹</Link><span>/</span><span>{collection?.name ?? '收藏夹详情'}</span></div>}
    <div className="page-heading">
      <div className="row wrap"><h1 id={heading}>{routeId ? collection?.name ?? '收藏夹详情' : '作品库'}</h1>
        {routeId ? collection && <span className="heading-meta tabular-nums" title={freeSpace}>{formatNumber(collection.archived_works)} 条</span>
          : stats.data && <span className="heading-meta tabular-nums" title={freeSpace}>
            {formatNumber(stats.data.total_works)} 条 · {formatBytes(stats.data.total_size_bytes)}
          </span>}
        {routeId && selectedAccount && <span className="muted"><AccountBadge account={selectedAccount} label /></span>}
        {collection?.account_archived_at && <small className="muted">账号已归档 · 只读</small>}
        {collection?.state === 'removed_from_source' && <small className="row muted"><Archive size={13} />源夹已移除 · 只读</small>}
      </div>
      {!routeId && (activeCount > 0 || failedCount > 0) && <div className="row wrap">
        {activeCount > 0 && <details className="popover library-processing" onKeyDown={(event) => {
          if (event.key !== 'Escape' || !event.currentTarget.open) return
          event.preventDefault()
          event.stopPropagation()
          event.currentTarget.open = false
          event.currentTarget.querySelector('summary')?.focus()
        }}>
          <summary className="pill tone-progress"><i className="status-dot" />{formatNumber(activeCount)} 项处理中</summary>
          <div className="popover-panel">{processing.map((status) => <button type="button" className="button flat small" key={status}
            onClick={(event) => {
              const menu = event.currentTarget.closest('details')
              if (menu) { menu.open = false; menu.querySelector('summary')?.focus() }
              change({ archive_status: status })
            }}>{archiveLabels[status]} · {formatNumber(statusCounts?.[status])}</button>)}</div>
        </details>}
        {failedCount > 0 && <button type="button" className="pill tone-danger" onClick={() => change({ archive_status: 'failed' })}>{formatNumber(failedCount)} 项失败</button>}
      </div>}
      {collection && <SyncMenu accountId={collection.account_id} collectionId={collection.id} removed={collection.state !== 'present'} />}
    </div>
    {collection && <div className={collection.description ? 'collection-summary' : undefined}>
      {collection.description && <p>{collection.description}</p>}
      <p className="subtle tabular-nums">已归档 {formatNumber(collection.archived_works)} / 上游 {formatNumber(collection.reported_item_count)}
        {!!unavailableTotal && <> · {formatNumber(retained.data)} 失效已留存</>}
        {' · '}{collection.last_sync_at ? <>同步于 <Time value={collection.last_sync_at} mode="relative" /></> : '尚未同步'}
      </p>
    </div>}
    {!invalidCollection && <WorkFilterBar filters={query} change={change} clear={clear} dateFrom={dateFrom} dateTo={dateTo}
      needsOrderAccount={needsOrderAccount} accountSelect={!routeId && <AccountScopeSelect />} />}
    {count > 0 && <button type="button" className="button small selected" onClick={() => { setIncoming(undefined); results.reload() }}>
      有 {count} 条新归档作品 · 点击刷新
    </button>}
    <div ref={grid} className="library-grid-start">
      <ErrorNotice error={collectionResult.error ?? results.error} retry={collectionResult.error ? collectionResult.reload : results.reload} />
      {sort === 'source_order' && !collectionId && !accounts.data && <ErrorNotice error={accounts.error} retry={accounts.reload} />}
      {invalidCollection && <EmptyState title="收藏夹不存在" action={<Link className="button" to="/collections">返回收藏夹</Link>} />}
      {badDates && <div className="notice tone-warn">发布止日必须在起日之后，请调整发布时间范围。</div>}
      {localTrap && !isUnknownAccount && <EmptyState title="本地导入作品没有抖音账号归属" action={<div className="row wrap">
        <button type="button" className="button primary" onClick={() => void setParams({ source: 'local_import' })}>查看全部账号的本地导入</button>
        <button type="button" className="button" onClick={() => void setParams({ account_id: String(selectedAccountId) })}>
          查看「{selectedAccount ? accountLabel(selectedAccount) : `账号 #${selectedAccountId}`}」的全部作品
        </button>
      </div>} />}
      {(results.loading || (accounts.loading && (missingScope || (sort === 'source_order' && !collectionId)))) && <SkeletonGrid />}
      {results.data && (works.length ? <div className="work-grid">
        {works.map((work) => <WorkCard key={work.id} work={work} href={`?${searchForWork(work.id)}`} overlay />)}
      </div> : <EmptyState title={page > 1 ? '当前页没有作品' : source === 'local_import' ? '没有匹配的本地导入作品' : hasFilters ? '没有匹配的作品'
        : collectionId ? '该收藏夹暂无本地作品' : lost ? '目前还没有失效作品' : selectedAccount ? `「${accountLabel(selectedAccount)}」暂无归档作品` : '档案库还是空的'}
        action={page > 1 ? <button type="button" className="button" onClick={() => goToPage(1)}>返回第一页</button>
          : source === 'local_import' ? <div className="row wrap">
            <Link className="button primary" to="/import">前往本地导入</Link>
            {hasLocalImportFilters && <button className="button" type="button" onClick={() => {
              setIncoming(undefined)
              void setParams({ source: 'local_import' }, { replace: true })
            }}>重置筛选</button>}
          </div>
          : hasFilters ? <button type="button" className="button" onClick={clear}>重置筛选</button>
            : collection ? collection.state === 'present' && <SyncMenu accountId={collection.account_id} collectionId={collection.id} />
              : !lost && !selectedAccount?.is_archived && ((selectedAccount ? selectedAccount.auth_status === 'active' : activeAccounts.length > 0)
                ? <div className="row wrap"><Link className="button primary" to={scoped('/jobs')}>前往同步</Link><button type="button" className="button" onClick={openIngest}>单链归档</button><Link className="button" to="/import">本地导入</Link></div>
                : <div className="row wrap"><Link className="button primary" to="/import">本地导入</Link>
                  <Link className="button" to={needsNewAccount ? '/settings?action=new-account' : withAccountParam('/settings?action=import-cookie', selectedAccountId)}>
                    {needsNewAccount ? '新增账号' : '配置账号'}
                  </Link></div>)}>
        {source === 'local_import' && !hasLocalImportFilters ? '导入作品后在此查看' : hasFilters ? '调整筛选或关键词后再试'
          : !lost && !collectionId && '同步或导入作品后在此查看'}
      </EmptyState>)}
      {results.data && <Pagination page={page} pageSize={pageSize} total={results.data.total} onPage={goToPage} onSize={(size) => {
        savePreference(pageSizeKey, String(size))
        change({ page_size: size === 24 ? undefined : String(size) })
      }} />}
    </div>
    {workId && <WorkDetailModal workId={workId} summary={works[currentIndex]} close={hideWork}
      position={currentIndex >= 0 ? `${currentIndex + 1} / ${works.length}` : undefined}
      previous={currentIndex > 0 ? () => {
        const work = works[currentIndex - 1]
        if (work) void setParams(searchForWork(work.id), { replace: true, state: location.state })
      } : undefined}
      next={currentIndex >= 0 && currentIndex + 1 < works.length ? () => {
        const work = works[currentIndex + 1]
        if (work) void setParams(searchForWork(work.id), { replace: true, state: location.state })
      } : undefined} />}
  </section>
}

import { Archive, Search, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import type { CollectionView } from '../api/types'
import { AccountBadge } from '../components/AccountBadge'
import { AccountScopeSelect } from '../components/AccountSelect'
import { readPreference, savePreference } from '../utils/safety'
import { useVault } from '../components/Layout/VaultProvider'
import { SyncMenu } from '../components/SyncMenu'
import { EmptyState, ErrorNotice, MediaImage, Placeholder, SkeletonGrid, Time } from '../components/ui'

const states = { all: '全部', present: '源站存在', removed_from_source: '已移除快照' }

const groupPreference = 'dy_vault_collections_group'
const collectionAccount = (item: CollectionView) => ({
  id: item.account_id, label: item.account_label, nickname: item.account_nickname, archived_at: item.account_archived_at,
})

function CollectionCard({ item, showAccount }: { item: CollectionView; showAccount?: boolean }) {
  const covers = item.cover_thumb_urls.slice(0, 4)
  const removed = item.state === 'removed_from_source'
  const reported = item.reported_item_count
  const ratio = reported && reported > 0 ? Math.min(1, item.archived_works / reported) : undefined
  return <Link className="collection-card" to={String(item.id)}>
    <div className={`collection-cover ${removed ? 'collection-removed' : ''}`}>
      {covers.length <= 1 ? <MediaImage url={covers[0]} fallback={<Placeholder collection />} />
        : <div className="collection-collage">{Array.from({ length: 4 }, (_, index) =>
          <div key={index}><MediaImage url={covers[index]} /></div>)}</div>}
      {removed && <span className="cover-pill cover-top-left"><Archive size={12} />只读快照</span>}
      {item.unavailable_works > 0 && <span className="cover-pill cover-top-right cover-preserved"
        title={`夹内 ${item.unavailable_works} 个作品已在源站失效`}><ShieldCheck size={12} />{item.unavailable_works}</span>}
    </div>
    <div className="collection-caption">
      <h2 className="truncate" title={item.name}>{item.name}</h2>
      {showAccount && <AccountBadge account={collectionAccount(item)} label />}
      <div className="spread muted" title={reported !== item.archived_works ? '本地归档数包含已移除作品。上游统计也可能包含尚未回填或不可见的条目。' : undefined}>
        <span>{item.archived_works} / {reported ?? '—'} 已归档</span>
      </div>
      {ratio !== undefined && <div className={`coverage ${ratio === 1 && !removed ? 'covered' : ''}`}><i style={{ transform: `scaleX(${ratio})` }} /></div>}
      <p className="subtle">{removed ? <>源夹移除于 <Time value={item.removed_at} mode="relative" /></>
        : item.last_sync_at ? <>同步于 <Time value={item.last_sync_at} mode="relative" /></> : '尚未同步'}</p>
    </div>
  </Link>
}

export function CollectionsPage() {
  const { collections, showAccountContext, selectedAccountId, selectedAccount, accountMap } = useVault()
  const [group, setGroup] = useState(() => readPreference(groupPreference) === 'true')
  const aggregate = showAccountContext && selectedAccountId === undefined
  const [params, setParams] = useSearchParams()
  const state = params.get('state') ?? 'all'
  const q = params.get('q') ?? ''
  const items = collections.data?.filter((item) => (state === 'all' || state === item.state)
    && item.name.toLocaleLowerCase().includes(q.trim().toLocaleLowerCase()))
  const groups = new Map<number, CollectionView[]>()
  if (aggregate && group) {
    for (const item of items ?? []) {
      const list = groups.get(item.account_id) ?? []
      list.push(item)
      groups.set(item.account_id, list)
    }
  }
  const readOnlyCount = collections.data?.filter((item) => item.state === 'removed_from_source' || item.account_archived_at).length
  function change(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (!value || value === 'all') next.delete(key)
    else next.set(key, value)
    void setParams(next, { replace: true })
  }
  return <section className="page">
    <div className="page-heading"><div className="row wrap"><h1>收藏夹</h1>
      {collections.data && <span className="heading-meta tabular-nums">{collections.data.length} 个{readOnlyCount ? ` · ${readOnlyCount} 只读` : ''}</span>}
    </div><SyncMenu /></div>
    <div className="toolbar collection-toolbar">
      <AccountScopeSelect />
      {aggregate && <label className="row"><input className="switch" type="checkbox" role="switch" checked={group}
        onChange={(event) => { setGroup(event.target.checked); savePreference(groupPreference, String(event.target.checked)) }} />按账号分组</label>}
      <div className="segmented" role="group" aria-label="收藏夹状态">
        {Object.entries(states).map(([key, label]) => <button type="button" key={key} aria-pressed={key === state}
          className={key === state ? 'selected' : ''} onClick={() => change('state', key)}>{label}</button>)}
      </div>
      <label className="search-box compact"><Search size={15} /><input aria-label="筛选收藏夹名称" placeholder="筛选收藏夹名称" value={q}
        onChange={(event) => change('q', event.target.value)} /></label>
    </div>
    <ErrorNotice error={collections.error} retry={collections.reload} />
    {collections.loading && <SkeletonGrid collections />}
    {items && (items.length ? aggregate && group ? <div className="stack">
      {[...groups].map(([id, entries]) => <section key={id} className="stack">
        <h2><AccountBadge account={accountMap.get(id) ?? collectionAccount(entries[0]!)} size="sm" label /></h2>
        <div className="collection-grid">{entries.map((item) => <CollectionCard key={item.id} item={item} />)}</div>
      </section>)}
    </div> : <div className="collection-grid">{items.map((item) => <CollectionCard key={item.id} item={item} showAccount={aggregate} />)}</div>
      : <EmptyState title={collections.data?.length ? '当前筛选无结果' : selectedAccount?.is_archived ? '该归档账号没有收藏夹快照' : '尚未同步收藏夹'}
        action={collections.data?.length ? <button type="button" className="button" onClick={() => void setParams(selectedAccountId === undefined ? {} : { account_id: String(selectedAccountId) })}>清除筛选</button>
          : !selectedAccount?.is_archived && <SyncMenu />}>
        同步后在此查看收藏夹
      </EmptyState>)}
  </section>
}

import { Plus, Search } from 'lucide-react'
import { useEffect, useEffectEvent, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { CreatorSort, CreatorView } from '../api/types'
import { AccountBadge } from '../components/AccountBadge'
import { AccountScopeSelect } from '../components/AccountSelect'
import { AddCreatorModal } from '../components/creators/AddCreatorModal'
import { CreatorCard } from '../components/creators/CreatorCard'
import { creatorAccount, creatorHref } from '../components/creators/creatorStatus'
import { useVault } from '../components/Layout/VaultProvider'
import { SyncMenu } from '../components/SyncMenu'
import { EmptyState, ErrorNotice, SkeletonGrid } from '../components/ui'
import { useResource } from '../hooks/useResource'
import { editing, enumParam, readPreference, savePreference } from '../utils/safety'

const sortNames: Record<CreatorSort, string> = { last_sync_desc: '最近同步', works_desc: '归档最多', name_asc: '名称', created_desc: '最近添加' }
const groupPreference = 'dy_vault_creators_group'
const segments = [
  { id: 'all', label: '全部', match: (item: CreatorView) => item.state === 'active' },
  { id: 'online', label: '在线订阅', match: (item: CreatorView) => item.state === 'active' && item.kind === 'online' && item.sync_enabled },
  { id: 'local', label: '本地导入', match: (item: CreatorView) => item.state === 'active' && item.kind === 'local' },
  { id: 'paused', label: '已暂停', match: (item: CreatorView) => item.state === 'active' && item.kind === 'online' && !item.sync_enabled },
  { id: 'removed', label: '已移出', match: (item: CreatorView) => item.state === 'unsubscribed' },
]

export function CreatorsPage() {
  const { selectedAccount, selectedAccountId, showAccountContext, accounts, nonArchivedAccounts, accountMap } = useVault()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [group, setGroup] = useState(() => readPreference(groupPreference) === 'true')
  const aggregate = showAccountContext && selectedAccountId === undefined
  const canAdd = nonArchivedAccounts.length > 0 && !selectedAccount?.is_archived && (selectedAccountId === undefined || selectedAccount)
  const sort = enumParam(params.get('sort'), sortNames) ?? 'last_sync_desc'
  const add = params.get('add')
  const q = params.get('q') ?? ''
  const active = segments.find((segment) => segment.id === (params.get('state') ?? params.get('kind'))) ?? segments[0]!
  const creators = useResource(selectedAccountId !== undefined && !selectedAccount ? null : `${selectedAccountId ?? 'all'}:${sort}`, async (signal) => {
    const query = { account_id: selectedAccountId, include_unsubscribed: true, page_size: 100, sort }
    const first = await api.creators(query, signal)
    const all = [...first.items]
    for (let page = 2; page <= Math.ceil(first.total / first.page_size); page += 1) {
      all.push(...(await api.creators({ ...query, page }, signal)).items)
    }
    return [...new Map(all.map((item) => [item.id, item])).values()]
  }, 'creators')
  const items = creators.data ?? []
  const search = q.trim().toLocaleLowerCase().replace(/^@/, '')
  const visible = items.filter((item) => active.match(item) &&
    [item.nickname, item.unique_id].some((value) => value?.toLocaleLowerCase().includes(search)))
  const groups = new Map<number, CreatorView[]>()
  if (aggregate && group) for (const item of visible) {
    const entries = groups.get(item.account_id) ?? []
    entries.push(item)
    groups.set(item.account_id, entries)
  }
  const setQuery = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    void setParams(next, { replace: true })
  }
  const onShortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.key.toLowerCase() === 'a' && !event.ctrlKey && !event.metaKey && !event.altKey && canAdd
      && !editing(event.target) && !document.querySelector('dialog[open]')) {
      event.preventDefault()
      setQuery({ add: 'following' })
    }
  })
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => onShortcut(event)
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  }, [])
  const renderGrid = (entries: CreatorView[], showAccount = false) => <div className="creator-grid">{entries.map((item) =>
    <CreatorCard key={item.id} creator={item} showAccount={showAccount} onBind={() => void navigate(`${creatorHref(item.id)}?bind=1`)} />)}</div>
  const count = (id: string) => items.filter(segments.find((entry) => entry.id === id)!.match).length
  return <section className="page creators-page" aria-labelledby="creators-title">
    <div className="page-heading">
      <div className="row wrap"><h1 id="creators-title">博主</h1>
        {creators.data && <span className="heading-meta tabular-nums">{count('all')} 位{count('local') > 0 && ` · ${count('local')} 本地`}
          {count('paused') > 0 && ` · ${count('paused')} 已暂停`}</span>}</div>
      {canAdd && <div className="row wrap"><SyncMenu scope="creators" />
        <button type="button" className="button primary" title="添加博主 (A)" onClick={() => setQuery({ add: 'following' })}><Plus size={16} />添加博主</button></div>}
    </div>
    <div className="toolbar creator-toolbar">
      <AccountScopeSelect />
      {aggregate && <label className="row"><input className="switch" type="checkbox" role="switch" checked={group}
        onChange={(event) => { setGroup(event.target.checked); savePreference(groupPreference, String(event.target.checked)) }} />按账号分组</label>}
      <div className="segmented" role="group" aria-label="博主类型">{segments.filter((item) => item.id !== 'removed' || count('removed') > 0 || active.id === 'removed')
        .map((item) => <button key={item.id} type="button" className={active.id === item.id ? 'selected' : ''} aria-pressed={active.id === item.id} onClick={() => setQuery({
          state: ['paused', 'removed'].includes(item.id) ? item.id : undefined, kind: ['online', 'local'].includes(item.id) ? item.id : undefined,
        })}>{item.label}{creators.data && <span className="tabular-nums"> {count(item.id)}</span>}</button>)}</div>
      <label className="search-box compact"><Search size={15} /><input aria-label="筛选昵称或抖音号" placeholder="筛选昵称或抖音号" value={q} maxLength={256}
        onChange={(event) => setQuery({ q: event.target.value })} /></label>
      <select aria-label="博主排序" value={sort} onChange={(event) => setQuery({ sort: event.target.value === 'last_sync_desc' ? undefined : event.target.value })}>
        {Object.entries(sortNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
    </div>
    <ErrorNotice error={creators.error} retry={creators.reload} />
    {(creators.loading || accounts.loading) && <SkeletonGrid variant="creators" />}
    {creators.data && (visible.length ? aggregate && group ? [...groups].map(([id, entries]) => <section key={id} className="stack">
      <h2 className="row"><AccountBadge account={accountMap.get(id) ?? creatorAccount(entries[0]!)} size="sm" label />
        <span className="heading-meta">· {entries.length} 位</span></h2>{renderGrid(entries)}</section>)
      : renderGrid(visible, aggregate) : <EmptyState title={q || active.id !== 'all' ? '当前筛选无结果' : selectedAccount?.is_archived ? '该归档账号没有博主' : '还没有博主'}
        action={q || active.id !== 'all' ? <button type="button" className="button" onClick={() => setQuery({ q: undefined, state: undefined, kind: undefined })}>清除筛选</button>
          : canAdd ? <button type="button" className="button primary" onClick={() => setQuery({ add: 'following' })}>添加博主</button>
            : !selectedAccount?.is_archived && <Link className="button" to="/settings#account">前往设置添加账号</Link>}>
        {!q && active.id === 'all' && !selectedAccount?.is_archived && '订阅抖音博主，或将本地作品按博主归档。'}
      </EmptyState>)}
    {canAdd && (add === 'following' || add === 'link') && <AddCreatorModal initialTab={add} onClose={() => setQuery({ add: undefined })} />}
  </section>
}

import { ShieldAlert } from 'lucide-react'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { AccountView, CreatorBatchResult, FollowingItem } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { accountCookieLink, accountSettingsLink, withAccountParam } from '../../utils/accounts'
import { formatNumber } from '../../utils/format'
import { editing } from '../../utils/safety'
import { Avatar, EmptyState, ErrorNotice, Pill } from '../ui'
import { creatorAccountIssue, creatorError, creatorHref, followingStopped, refreshCreators } from './creatorStatus'

const limit = 50

export function FollowingTab({ account, enabled, onLinkTab, action, checked, setChecked }: {
  account?: AccountView; enabled: boolean; onLinkTab: () => void; action: ReturnType<typeof useAction>
  checked: Map<string, FollowingItem>; setChecked: Dispatch<SetStateAction<Map<string, FollowingItem>>>
}) {
  const accountIssue = creatorAccountIssue(account)
  const initial = useResource(account ? String(account.id) : null,
    (signal) => api.accountFollowing(account!.id, {}, signal), undefined, enabled && !accountIssue)
  const pagination = useAction()
  const [extra, setExtra] = useState<FollowingItem[]>([])
  const [next, setNext] = useState<string | null>()
  const [query, setQuery] = useState('')
  const [added, setAdded] = useState<Map<string, number>>(new Map())
  const [result, setResult] = useState<CreatorBatchResult>()
  const [syncNow, setSyncNow] = useState(true)
  const search = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const sentinel = useRef<HTMLLIElement>(null)
  const firstPage = initial.data
  const items = [...new Map([...(firstPage?.items ?? []), ...extra].map((item) => [item.sec_uid, item])).values()]
  const q = query.trim().toLocaleLowerCase()
  const visible = items.filter((item) => `${item.nickname} @${item.unique_id ?? ''}`.toLocaleLowerCase().includes(q))
  const selectable = visible.filter((item) => !item.already_subscribed && !added.has(item.sec_uid))
  const allSelected = selectable.length > 0 && selectable.every((item) => checked.has(item.sec_uid))
  const someSelected = selectable.some((item) => checked.has(item.sec_uid))
  const cursor = next === undefined ? firstPage?.next_cursor : next
  const error = initial.error ?? pagination.error ?? action.error
  const errorCode = error instanceof ApiError ? error.code : undefined
  const verification = errorCode === 'ACCOUNT_VERIFICATION_REQUIRED' || account?.auth_status === 'verification_required'
  const expired = errorCode === 'ACCOUNT_SESSION_EXPIRED' || account?.auth_status === 'session_expired'
  const stopped = verification || expired || followingStopped(error)
  const invalidCursor = pagination.error instanceof ApiError && pagination.error.code === 'INVALID_CURSOR'
  const busy = action.pending || pagination.pending
  const canBind = Boolean(account && !account.is_archived && (!accountIssue || verification || expired))
  const canSync = !stopped && !accountIssue
  const canLoad = Boolean(enabled && cursor && canSync && !result && !invalidCursor)

  function changeSelection(rows: FollowingItem[], add: boolean) {
    setChecked((current) => {
      const selection = new Map(current)
      for (const item of rows) {
        if (!add) selection.delete(item.sec_uid)
        else if (selection.size < limit) selection.set(item.sec_uid, item)
      }
      return selection
    })
  }
  function loadMore() {
    if (!account || !cursor || !canLoad || busy) return
    void pagination.run(async () => {
      const page = await api.accountFollowing(account.id, { cursor })
      setExtra((current) => [...current, ...page.items])
      setNext(page.has_more ? page.next_cursor : null)
    })
  }
  function restartList() {
    setExtra([])
    setNext(undefined)
    pagination.setError(undefined)
    initial.reload()
  }
  const loadNextPage = useEffectEvent(loadMore)
  const autoLoad = canLoad && !busy && !error && !q
  useEffect(() => {
    const target = sentinel.current
    if (!target || !autoLoad || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadNextPage()
    }, { root: list.current })
    observer.observe(target)
    return () => observer.disconnect()
  }, [autoLoad, cursor])

  function submit() {
    if (!account || !checked.size || !canBind || busy) return
    void action.run(async () => {
      const response = await api.batchCreateCreators({
        account_id: account.id, sync_now: syncNow && canSync,
        items: [...checked.values()].map((item) => ({
          sec_uid: item.sec_uid, nickname: item.nickname, uid: item.uid, unique_id: item.unique_id, signature: item.signature,
          follower_count: item.follower_count, is_private: item.is_private, reported_aweme_count: item.aweme_count,
        })),
      })
      setAdded((current) => {
        const updated = new Map(current)
        for (const item of response.items) if (item.sec_uid) updated.set(item.sec_uid, item.id)
        return updated
      })
      setChecked(new Map())
      setResult(response)
      refreshCreators()
    })
  }

  const selectedNotice = checked.size > 0 ? `已选 ${checked.size} 位` : ''
  return <div className="stack following-panel" onKeyDown={(event) => {
    const checkbox = event.target instanceof HTMLInputElement && event.target.type === 'checkbox'
    if (event.key === '/' && (!editing(event.target) || checkbox)) { event.preventDefault(); search.current?.focus() }
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); submit() }
  }}>
    {verification ? <div className="notice tone-danger" role="alert">
      <ShieldAlert size={18} aria-hidden="true" /><span>请在官方页面人工完成验证后再试。</span>
      <a href="https://www.douyin.com/" target="_blank" rel="noopener noreferrer">前往处理</a>
      {account && <Link to={accountSettingsLink(account.id)}>验证后恢复</Link>}
    </div> : expired && account ? <div className="notice tone-warn" role="alert">
      <span>抖音登录态已过期，请更新 Cookie 后重试。</span>
      <Link to={accountCookieLink(account.id)}>前往设置更新 Cookie</Link>
    </div> : accountIssue && <div className="notice tone-warn">{accountIssue} {account && <Link to={accountCookieLink(account.id)}>账号设置</Link>}</div>}
    <ErrorNotice error={verification || expired ? undefined : initial.error ?? pagination.error}
      formatError={() => creatorError(initial.error ?? pagination.error)}
      retry={stopped || accountIssue ? undefined : initial.error ? initial.reload
        : invalidCursor ? restartList : pagination.error ? loadMore : undefined} />
    <ErrorNotice error={followingStopped(action.error) && (verification || expired) ? undefined : action.error}
      formatError={() => creatorError(action.error)} />
    {result ? <div className="stack">
      <p className="notice tone-ok">已订阅 {result.created_count + result.reactivated_count} 位博主
        {result.already_exists_count > 0 && `，${result.already_exists_count} 位已存在`}
        {result.job_id && `，同步任务 #${result.job_id} 已入队`}。</p>
      {result.sync_enqueue_error && <p className="notice tone-warn">订阅已保存，同步暂未入队，可稍后手动同步。</p>}
      <div className="row wrap"><button type="button" className="button" onClick={() => setResult(undefined)}>继续添加</button>
        <Link className="button primary" to={result.items.length === 1 ? creatorHref(result.items[0]!.id) : withAccountParam('/creators', account?.id)}>查看博主</Link>
      </div>
    </div> : <>
      <div className="spread wrap">
        <input ref={search} aria-label="筛选已加载的关注博主" placeholder="筛选昵称或抖音号" value={query} onChange={(event) => setQuery(event.target.value)} />
        <small className="muted" aria-live="polite">{q ? `在已加载的 ${items.length} 位中找到 ${visible.length} 位`
          : firstPage && !cursor && !stopped ? `已加载全部 ${items.length} 位`
            : `已加载 ${items.length}${firstPage?.total != null ? ` / ${firstPage.total}` : ''} 位关注`}</small>
      </div>
      {selectable.length > 0 && <label className="checkbox"><input ref={(element) => {
        if (element) element.indeterminate = someSelected && !allSelected
      }} type="checkbox" checked={allSelected} disabled={busy || !canBind}
        onChange={(event) => changeSelection(selectable, event.target.checked)} />全选已显示的可绑定项（{selectable.length}）</label>}
      <ul className="creator-follow-list" ref={list} aria-label="关注列表" aria-busy={initial.loading || pagination.pending} onKeyDown={(event) => {
        if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
        const rows = [...(list.current?.querySelectorAll<HTMLInputElement>('input:not(:disabled)') ?? [])]
        const current = rows.indexOf(document.activeElement as HTMLInputElement)
        if (current < 0) return
        event.preventDefault()
        const index = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1
          : Math.max(0, Math.min(rows.length - 1, current + (event.key === 'ArrowDown' ? 1 : -1)))
        rows[index]?.focus()
      }}>
        {visible.map((item) => {
          const linked = added.get(item.sec_uid) ?? (item.already_subscribed ? item.creator_id : null)
          const selected = checked.has(item.sec_uid)
          return <li key={item.sec_uid} className="follow-row">
            <label className="row">
              <input type="checkbox" checked={Boolean(linked) || selected} aria-label={item.nickname}
                disabled={busy || !canBind || Boolean(linked) || (!selected && checked.size >= limit)}
                onChange={(event) => changeSelection([item], event.target.checked)} />
              <Avatar size={40} preview url={item.avatar_preview_url} name={item.nickname} />
              <span className="follow-identity"><strong className="truncate">{item.nickname} {item.unique_id && <small>@{item.unique_id}</small>}</strong>
                {item.signature && <small className="truncate muted">{item.signature}</small>}
              </span>
            </label>
            <div className="row wrap">
              {linked ? <Link className="text-button" to={creatorHref(linked)}><Pill tone="ok">已绑定 · 查看</Pill></Link>
                : item.creator_state === 'unsubscribed' && <Pill>可恢复订阅</Pill>}
              {!linked && item.local_match_creator_id && <Link className="text-button" onClick={(event) => {
                if (checked.size > 0 && !window.confirm('前往绑定本地博主会清空当前勾选，继续？')) event.preventDefault()
              }}
                to={`${creatorHref(item.local_match_creator_id)}?bind=1`}>同名本地博主 · 前往绑定</Link>}
              {item.aweme_count != null && <small className="muted">作品 {formatNumber(item.aweme_count)}</small>}
            </div>
          </li>
        })}
        {(initial.loading || pagination.pending) && Array.from({ length: 3 }, (_, index) =>
          <li key={index} className="follow-row" aria-hidden="true"><span className="skeleton skeleton-line" /></li>)}
        {canLoad && <li className="follow-page-sentinel" ref={sentinel} aria-hidden="true" />}
      </ul>
      {firstPage && visible.length === 0 && (q ? <p className="muted">已加载的关注中没有匹配项</p>
        : !cursor && <EmptyState title="尚未关注博主" action={<button type="button" className="button" onClick={onLinkTab}>改用粘贴主页链接</button>} />)}
      {canLoad && <button type="button" className="button" disabled={busy} onClick={loadMore}>
        {pagination.pending ? '正在加载…' : '加载更多关注'}
      </button>}
      {checked.size >= limit && <small className="muted">单次最多绑定 50 位，可分批添加。</small>}
      {syncNow && canSync && checked.size > 10 && <small className="text-warn">所选 {checked.size} 位博主将按账号串行同步，可能需要较长时间。</small>}
      {stopped && items.length > 0 && <small className="muted">仍可绑定已加载的博主。账号就绪后可在博主页手动同步。</small>}
      <footer className="creator-modal-footer spread wrap">
        <label className="checkbox"><input type="checkbox" checked={syncNow && canSync} disabled={busy || !canSync}
          onChange={(event) => setSyncNow(event.target.checked)} />绑定后立即开始增量同步</label>
        <span className="sr-only" aria-live="polite">{selectedNotice}</span>
        <button type="button" className="button primary" title="⌘/Ctrl + Enter" disabled={busy || !checked.size || !canBind}
          onClick={submit}>{action.pending ? '正在绑定…' : `绑定所选（${checked.size}）`}</button>
      </footer>
    </>}
  </div>
}

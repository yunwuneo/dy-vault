import { useState } from 'react'
import { api } from '../../api/client'
import type { CreatorView } from '../../api/types'
import { useDebounce } from '../../hooks/useDebounce'
import { useResource } from '../../hooks/useResource'
import { Avatar, ErrorNotice } from '../ui'
import { creatorAccount } from './creatorStatus'
import { AccountBadge } from '../AccountBadge'
import { useVault } from '../Layout/VaultProvider'

export function CreatorPicker({ accountId, value, onChange, online, excludeId, disabled, label = '搜索博主', initialName }: {
  accountId?: number; value?: number; onChange: (id?: number, creator?: CreatorView) => void
  online?: boolean; excludeId?: number; disabled?: boolean; label?: string; initialName?: string
}) {
  const { showAccountContext } = useVault()
  const [input, setInput] = useState('')
  const [page, setPage] = useState(1)
  const [expanded, setExpanded] = useState(false)
  const q = useDebounce(input.trim(), 220)
  const query = { account_id: accountId, q: q || undefined, kind: online ? 'online' as const : undefined,
    include_unsubscribed: online || Boolean(excludeId), page, page_size: 20 }
  const results = useResource(expanded ? JSON.stringify(query) : null, (signal) => api.creators(query, signal), 'creators')
  const selected = useResource(value ? String(value) : null, (signal) => api.creator(value!, signal), 'creators')
  const items = results.data?.items.filter((item) => item.id !== excludeId) ?? []
  const chosen = selected.data?.nickname ?? initialName
  return <div className="creator-picker stack tight">
    <div className="row wrap">
      <button type="button" className="button small" disabled={disabled} aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {chosen ?? (value ? '正在读取所选博主…' : '选择博主')}
      </button>
      {value !== undefined && <button type="button" className="text-button" disabled={disabled} onClick={() => onChange()}>清除</button>}
    </div>
    <ErrorNotice error={selected.error} retry={selected.reload} />
    {expanded && !disabled && <>
      <input aria-label={label} placeholder="搜索昵称、抖音号" maxLength={256} value={input}
        onChange={(event) => { setInput(event.target.value); setPage(1) }} />
      <ErrorNotice error={results.error} retry={results.reload} />
      {results.loading && <small role="status">正在加载博主…</small>}
      {results.data && items.length === 0 && <small className="muted">没有匹配的博主</small>}
      <div className="option-list">{items.map((item) => {
        const reason = online && item.state !== 'active' ? '已移出订阅'
          : online && (item.is_private || ['private', 'banned', 'not_found'].includes(item.upstream_status)) ? '主页失效' : undefined
        return <button key={item.id} type="button" className="option-row row wrap" aria-pressed={value === item.id}
          disabled={Boolean(reason)} title={reason} onClick={() => { onChange(item.id, item); setExpanded(false) }}>
          <Avatar size={20} url={item.avatar_url} name={item.nickname} /><span>{item.nickname}</span>
          {showAccountContext && accountId === undefined && <AccountBadge account={creatorAccount(item)} size="sm" label />}
          <small className="muted">{reason ?? (item.kind === 'local' ? '本地博主' : item.sync_enabled ? item.unique_id && `@${item.unique_id}` : '已暂停 · 可手动同步')}</small>
          <small className="muted">{item.archived_works} 已归档</small>
        </button>
      })}</div>
      {results.data && results.data.total > 20 && <div className="row">
        <button type="button" className="button small" disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
        <small>第 {page} 页</small>
        <button type="button" className="button small" disabled={page * 20 >= results.data.total} onClick={() => setPage(page + 1)}>下一页</button>
      </div>}
    </>}
  </div>
}

import { Check, Search, ShieldCheck, SlidersHorizontal, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { useRef, useState } from 'react'
import { api } from '../../api/client'
import type { AuthorAggregate, WorkFilters as Filters } from '../../api/types'
import { useDebounce } from '../../hooks/useDebounce'
import { useResource } from '../../hooks/useResource'
import { archiveLabels, availabilityLabels, codecLabels, sortLabels, sourceLabels, workLabels } from '../../utils/labels'
import { Dialog, ErrorNotice } from '../ui'

export type FilterChange = (changes: Record<string, string | undefined>) => void
const sourceOptions = { all: '全部', ...sourceLabels }
const availabilityOptions = { unavailable: '全部失效', ...Object.fromEntries(Object.entries(availabilityLabels).filter(([key]) => key !== 'active')) }
export const unavailable = (value: Filters['availability']) => Boolean(value && value !== 'all' && value !== 'active')

function FilterSelect({ name, value, options, empty, change, disable, disabledReason }: {
  name: string; value?: string; options: Record<string, string>; empty?: string
  change: (value: string | undefined) => void; disable?: string; disabledReason?: string
}) {
  return <select aria-label={name} className={value && empty ? 'selected' : ''} value={value ?? ''}
    title={disable ? disabledReason ?? `${options[disable]}（仅单一来源或收藏夹）` : undefined}
    onChange={(event) => change(event.target.value || undefined)}>
    {empty && <option value="">{empty}</option>}
    {Object.entries(options).map(([id, label]) => <option key={id} value={id} disabled={id === disable}>
      {id === disable ? disabledReason ?? `${label}（需选来源）` : label}
    </option>)}
  </select>
}

function AuthorPicker({ value, change, accountId }: { value?: string; accountId?: number; change: (author?: string) => void }) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<AuthorAggregate>()
  const debounced = useDebounce(search, 220)
  const authors = useResource(open ? JSON.stringify([debounced, accountId]) : null, (signal) => api.authors({ q: debounced, account_id: accountId }, signal))
  const lookup = useResource(value && selected?.sec_uid !== value ? JSON.stringify([value, accountId]) : null,
    (signal) => api.authors({ q: value, account_id: accountId }, signal))
  const author = (selected?.sec_uid === value ? selected : undefined) ?? lookup.data?.items.find((item) => item.sec_uid === value)
  return <>
    <button type="button" className={`button small ${value ? 'selected' : ''}`} aria-haspopup="dialog" aria-expanded={open}
      onClick={() => { setSearch(''); setOpen(true) }}>{author?.nickname || (value ? '已选作者' : '作者')}</button>
    {open && <Dialog title="筛选作者" className="picker-dialog" onClose={() => setOpen(false)}>
      <div className="dialog-body stack">
        <label className="search-box"><Search size={16} /><input autoFocus maxLength={256} placeholder="搜索昵称、抖音号或 sec_uid"
          aria-label="搜索作者" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
        <div className="option-list">
          <button type="button" className="button flat" onClick={() => { change(); setOpen(false) }}>全部作者</button>
          {authors.loading && <p className="muted">正在搜索…</p>}
          <ErrorNotice error={authors.error} retry={authors.reload} />
          {authors.data?.items.length === 0 && <p className="muted">没有匹配的作者。</p>}
          {authors.data?.items.map((item) => <button type="button" className="author-option button flat" key={item.sec_uid ?? item.uid}
            disabled={!item.sec_uid} title={item.sec_uid ? undefined : '该作者暂无可用于筛选的 sec_uid'}
            onClick={() => { setSelected(item); change(item.sec_uid ?? undefined); setOpen(false) }}>
            <span className="truncate">{item.nickname || '未知作者'}{item.unique_id && <small className="muted"> @{item.unique_id}</small>}</span>
            <small>{item.archived_works} 已归档</small>{item.sec_uid === value && <Check size={14} />}
          </button>)}
        </div>
      </div>
    </Dialog>}
  </>
}

export function WorkFilterBar({ filters, change, clear, dateFrom, dateTo, needsOrderAccount, accountSelect }: {
  filters: Filters; change: FilterChange; clear: () => void; dateFrom?: string; dateTo?: string; needsOrderAccount: boolean; accountSelect?: ReactNode
}) {
  const [more, setMore] = useState(false)
  const moreButton = useRef<HTMLButtonElement>(null)
  const lost = unavailable(filters.availability)
  const sourceOrderAllowed = !needsOrderAccount && filters.source !== 'local_import' && Boolean(filters.collection_id) !== Boolean(filters.source && filters.source !== 'all')
  const source = filters.source ?? 'all'
  const secondary = [
    ['q', filters.q && `搜索 · ${filters.q}`],
    ['work_type', filters.work_type && filters.work_type !== 'all' && workLabels[filters.work_type]],
    ['codec', filters.codec && filters.codec !== 'all' && codecLabels[filters.codec]],
    ['archive_status', filters.archive_status && filters.archive_status !== 'all' && archiveLabels[filters.archive_status]],
    ['author_sec_uid', filters.author_sec_uid && '已选作者'],
    ['published_from', dateFrom && `发布起日 ${dateFrom}`],
    ['published_to', dateTo && `发布止日 ${dateTo}`],
    ['include_removed_relations', filters.include_removed_relations === false && '仅源列表仍存在'],
  ] as const
  const active = secondary.filter(([, label]) => label)
  const filterControls = (mobile = false) => <div className={mobile ? 'stack' : 'row compact-filter'}>
    <FilterSelect name="作品类型" value={filters.work_type} empty="类型" options={workLabels} change={(value) => change({ work_type: value })} />
    <FilterSelect name="视频编码" value={filters.codec} empty="编码" options={codecLabels} change={(value) => change({ codec: value })} />
    <FilterSelect name="归档状态" value={filters.archive_status} empty="状态" options={archiveLabels} change={(value) => change({ archive_status: value })} />
    <AuthorPicker key={filters.account_id ?? 'all'} accountId={filters.account_id} value={filters.author_sec_uid} change={(value) => change({ author_sec_uid: value })} />
  </div>
  return <div className="filter-area">
    <div className="work-filter">
      {accountSelect}
      <div className="segmented source-tabs" role="group" aria-label="作品来源">
        {Object.entries(sourceOptions).map(([key, label]) => <button type="button" key={key} className={source === key && (!lost || key !== 'all') ? 'selected' : ''}
          aria-pressed={source === key && (!lost || key !== 'all')}
          onClick={() => {
            const validOrder = key !== 'local_import' && Boolean(filters.collection_id) !== (key !== 'all')
            change({ source: key === 'all' ? undefined : key,
              ...(key === 'all' ? { availability: undefined } : {}),
              ...(!validOrder && filters.sort === 'source_order' ? { sort: key === 'local_import' || !filters.collection_id ? undefined : 'first_seen_desc' } : {}) })
          }}>{label}</button>)}
        <button type="button" className={`lost-tab ${lost ? 'selected' : ''}`} aria-pressed={lost} onClick={() => change({ availability: lost ? undefined : 'unavailable' })}>
          <ShieldCheck size={14} />已失效专区
        </button>
      </div>
      <div className="row work-filter-right">
        {filterControls()}
        <FilterSelect name="作品排序" value={filters.sort} options={sortLabels} disable={sourceOrderAllowed ? undefined : 'source_order'}
          disabledReason={source === 'local_import' ? '本地导入无源列表顺序' : needsOrderAccount ? '源列表顺序（请先选择单个账号）' : undefined} change={(value) => change({ sort: value })} />
        <button type="button" ref={moreButton} className={`button small ${active.length ? 'selected' : ''}`} aria-label="更多筛选" title="更多筛选"
          onClick={() => setMore(true)}><SlidersHorizontal size={15} /><span className="mobile-label">筛选{active.length ? ` (${active.length})` : ''}</span></button>
      </div>
    </div>
    {lost && <div className="segmented options availability-options" role="group" aria-label="失效原因">
      {Object.entries(availabilityOptions).map(([key, label]) =>
        <button type="button" key={key} aria-pressed={filters.availability === key} className={filters.availability === key ? 'selected' : ''}
          onClick={() => change({ availability: key })}>{label}</button>)}
    </div>}
    {!!active.length && <div className="row wrap filter-chips">
      {active.map(([key, label]) => <button type="button" className="button small chip" key={key}
        onClick={() => change({ [key]: undefined })}>{label}<X size={12} /></button>)}
      <button type="button" className="button flat small" onClick={clear}>重置全部</button>
    </div>}
    {more && <Dialog title="筛选作品" className="filter-dialog" onClose={() => setMore(false)}>
      <div className="dialog-body stack">
        <div className="mobile-label">{filterControls(true)}</div>
        <div className="field-grid">
          <label className="field">发布起日<input type="date" value={dateFrom ?? ''} max={dateTo}
            onChange={(event) => change({ published_from: event.target.value || undefined })} /></label>
          <label className="field">发布止日<input type="date" value={dateTo ?? ''} min={dateFrom}
            onChange={(event) => change({ published_to: event.target.value || undefined })} /></label>
        </div>
        {dateFrom && dateTo && dateFrom > dateTo && <p className="notice tone-warn">发布止日必须在起日之后。</p>}
        <label className="checkbox"><input type="checkbox" checked={filters.include_removed_relations !== false}
          onChange={(event) => change({ include_removed_relations: event.target.checked ? undefined : 'false' })} />包含源站已移除关系</label>
        <p className="muted">取消点赞或移出收藏夹的作品仍可在本地浏览。关闭后只显示当前仍在源列表中的记录。</p>
        <div className="actions"><button type="button" className="button" onClick={clear}>重置</button>
          <button type="button" className="button primary" onClick={() => setMore(false)}>完成</button></div>
      </div>
    </Dialog>}
  </div>
}

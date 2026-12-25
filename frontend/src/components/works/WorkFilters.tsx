import { Check, Search, SlidersHorizontal, X } from 'lucide-react'
import { useId, useRef, useState, type ReactNode } from 'react'
import { api } from '../../api/client'
import type { AuthorAggregate, WorkFilters as Filters } from '../../api/types'
import { useDebounce } from '../../hooks/useDebounce'
import { useResource } from '../../hooks/useResource'
import { archiveLabels, availabilityLabels, codecLabels, sortLabels, sourceLabels, workLabels } from '../../utils/labels'
import { CreatorPicker } from '../creators/CreatorPicker'
import { Dialog, ErrorNotice } from '../ui'

export type FilterChange = (changes: Record<string, string | undefined>) => void
const sourceOptions = { all: '全部', like: '点赞', bookmark: '收藏', creator: '博主', manual_url: '手动', local_import: '导入' }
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
  const pickerId = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<AuthorAggregate>()
  const debounced = useDebounce(search, 220)
  const authors = useResource(open ? JSON.stringify([debounced, accountId]) : null, (signal) => api.authors({ q: debounced, account_id: accountId }, signal))
  const options = authors.data?.items.filter((item) => item.sec_uid)
  const lookup = useResource(value && selected?.sec_uid !== value ? JSON.stringify([value, accountId]) : null,
    (signal) => api.authors({ q: value, account_id: accountId }, signal))
  const author = (selected?.sec_uid === value ? selected : undefined) ?? lookup.data?.items.find((item) => item.sec_uid === value)
  function close() {
    setOpen(false)
    trigger.current?.focus()
  }
  return <div className="stack tight">
    <button type="button" ref={trigger} className={`button small fit ${value ? 'selected' : ''}`} aria-expanded={open}
      aria-controls={pickerId} onClick={() => { setSearch(''); setOpen(!open) }}>
      {value ? `作者 · ${author?.nickname || '已选'}` : '作者'}
    </button>
    {open && <div id={pickerId} className="stack tight" onKeyDown={(event) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
    }}>
      <label className="search-box"><Search size={16} /><input autoFocus maxLength={256} placeholder="搜索昵称、抖音号或 sec_uid"
        aria-label="搜索作者" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <div className="option-list">
        <button type="button" className="button flat" onClick={() => { change(); close() }}>全部作者</button>
        {authors.loading && <p className="muted">正在搜索…</p>}
        <ErrorNotice error={authors.error} retry={authors.reload} />
        {options?.length === 0 && <p className="muted">没有匹配的作者。</p>}
        {options?.map((item) => <button type="button" className="author-option button flat" key={item.sec_uid ?? item.uid}
          onClick={() => { setSelected(item); change(item.sec_uid ?? undefined); close() }}>
          <span className="truncate">{item.nickname || '未知作者'}{item.unique_id && <small className="muted"> @{item.unique_id}</small>}</span>
          <small className="tabular-nums">{item.archived_works} 已归档</small>{item.sec_uid === value && <Check size={14} />}
        </button>)}
      </div>
    </div>}
  </div>
}

export function WorkFilterBar({ filters, change, clear, dateFrom, dateTo, needsOrderAccount, accountSelect, creatorDetail }:  {
  filters: Filters; change: FilterChange; clear: () => void; dateFrom?: string; dateTo?: string; needsOrderAccount: boolean; accountSelect?: ReactNode; creatorDetail?: boolean
}) {
  const [more, setMore] = useState(false)
  const lost = unavailable(filters.availability)
  const sourceOrderAllowed = !needsOrderAccount && filters.source !== 'local_import' && Number(Boolean(filters.collection_id || filters.creator_id))
    + Number(Boolean(filters.source && !['all', 'creator'].includes(filters.source))) === 1
  const chosenCreator = useResource(filters.creator_id && !creatorDetail ? String(filters.creator_id) : null,
    (signal) => api.creator(filters.creator_id!, signal), 'creators')
  const source = filters.source ?? 'all'
  const secondary = [
    ['q', filters.q && `搜索 · ${filters.q}`],
    ['work_type', filters.work_type && filters.work_type !== 'all' && workLabels[filters.work_type]],
    ['codec', filters.codec && filters.codec !== 'all' && codecLabels[filters.codec]],
    ['archive_status', filters.archive_status && filters.archive_status !== 'all' && archiveLabels[filters.archive_status]],
    ['creator_id', !creatorDetail && filters.creator_id && `博主 · ${chosenCreator.data?.nickname ?? '已选'}`],
    ['author_sec_uid', filters.author_sec_uid && '已选作者'],
    ['published_from', dateFrom && `发布起日 ${dateFrom}`],
    ['published_to', dateTo && `发布止日 ${dateTo}`],
    ['include_removed_relations', filters.include_removed_relations === false && '仅源列表仍存在'],
  ] as const
  const active = secondary.filter(([, label]) => label)
  const secondaryCount = active.filter(([key]) => key !== 'q' && key !== 'archive_status').length
  return <div className="filter-area">
    <div className="work-filter">
      {accountSelect}
      <div className="segmented source-tabs" role="group" aria-label={creatorDetail ? '作品可用性' : '作品来源'}>
        {(creatorDetail ? [['all', '全部']] as const : Object.entries(sourceOptions) as [keyof typeof sourceOptions, string][]).map(([key, label]) => <button type="button" key={key} className={source === key && (!lost || key !== 'all') ? 'selected' : ''}
          aria-label={key === 'all' ? creatorDetail ? '全部作品' : '全部来源' : sourceLabels[key]} aria-pressed={source === key && (!lost || key !== 'all')}
          onClick={() => {
            const validOrder = key !== 'local_import' && !needsOrderAccount && Number(Boolean(filters.collection_id || filters.creator_id))
              + Number(!['all', 'creator'].includes(key)) === 1
            change({ source: key === 'all' ? undefined : key,
              ...(key === 'all' ? { availability: undefined } : {}),
              ...(!validOrder && filters.sort === 'source_order' ? { sort: key === 'local_import' || !filters.collection_id ? undefined : 'first_seen_desc' } : {}) })
          }}>{label}</button>)}
        <button type="button" className={`lost-tab ${lost ? 'selected' : ''}`} aria-label="已失效专区" aria-pressed={lost} onClick={() => change({ availability: lost ? undefined : 'unavailable' })}>
          已失效
        </button>
      </div>
      <div className="row work-filter-right">
        <FilterSelect name="归档状态" value={filters.archive_status} empty="状态" options={archiveLabels} change={(value) => change({ archive_status: value })} />
        <FilterSelect name="作品排序" value={filters.sort} options={sortLabels} disable={sourceOrderAllowed ? undefined : 'source_order'}
          disabledReason={source === 'local_import' ? '本地导入无源列表顺序' : source === 'creator' && !filters.creator_id ? '博主来源无统一列表顺序' : needsOrderAccount ? '源列表顺序（请先选择单个账号）' : undefined} change={(value) => change({ sort: value })} />
        <button type="button" className={`button small glass-pill ${secondaryCount ? 'selected' : ''}`} aria-haspopup="dialog"
          aria-expanded={more} onClick={() => setMore(true)}><SlidersHorizontal size={15} />筛选{secondaryCount ? ` ${secondaryCount}` : ''}</button>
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
      <button type="button" className="button flat small" onClick={clear}>重置</button>
    </div>}
    {more && <Dialog title="筛选作品" className="filter-dialog" onClose={() => setMore(false)}>
      <div className="dialog-body stack">
        <div className="field-grid">
          <label className="field">作品类型<FilterSelect name="作品类型" value={filters.work_type} empty="全部类型"
            options={workLabels} change={(value) => change({ work_type: value })} /></label>
          <label className="field">视频编码<FilterSelect name="视频编码" value={filters.codec} empty="全部编码"
            options={codecLabels} change={(value) => change({ codec: value })} /></label>
        </div>
        {!creatorDetail && <AuthorPicker key={filters.account_id ?? 'all'} accountId={filters.account_id}
          value={filters.author_sec_uid} change={(value) => change({ author_sec_uid: value, creator_id: undefined })} />}
        {!creatorDetail && !filters.collection_id && <div className="stack tight"><strong>博主</strong>
          <CreatorPicker key={filters.account_id ?? 'all'} accountId={filters.account_id} value={filters.creator_id}
            onChange={(value) => change({ creator_id: value ? String(value) : undefined, author_sec_uid: undefined })} /></div>}
        <div className="field-grid">
          <label className="field">发布起日<input type="date" value={dateFrom ?? ''} max={dateTo}
            onChange={(event) => change({ published_from: event.target.value || undefined })} /></label>
          <label className="field">发布止日<input type="date" value={dateTo ?? ''} min={dateFrom}
            onChange={(event) => change({ published_to: event.target.value || undefined })} /></label>
        </div>
        {dateFrom && dateTo && dateFrom > dateTo && <p className="notice tone-warn">发布止日必须在起日之后。</p>}
        <label className="checkbox"><input type="checkbox" checked={filters.include_removed_relations !== false}
          onChange={(event) => change({ include_removed_relations: event.target.checked ? undefined : 'false' })} />包含源站已移除关系</label>
        <p className="muted">关闭后仅显示当前仍在抖音列表中的作品。</p>
        <div className="actions"><button type="button" className="button" onClick={clear}>重置</button>
          <button type="button" className="button primary" onClick={() => setMore(false)}>完成</button></div>
      </div>
    </Dialog>}
  </div>
}

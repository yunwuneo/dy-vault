import { ChevronDown, GitMerge } from 'lucide-react'
import { useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { listImportCreatorGroups, listImportItems } from '../../api/endpoints'
import type { ImportBatchView, ImportBulkSelectInput, ImportCreatorConfigPatch, ImportCreatorGroup, ImportCreatorOverride, ImportCreatorRemap, ImportCreatorStrategy, ImportItemQuery, ImportItemView } from '../../api/types'
import { useResource } from '../../hooks/useResource'
import { formatNumber } from '../../utils/format'
import { CreatorPicker } from '../creators/CreatorPicker'
import { ErrorNotice, Pagination, Pill } from '../ui'
import { ImportDefaultCreator } from './ImportTargetConfig'

const selectableCandidate = ({ match_status, creator_action }: ImportItemView) =>
  creator_action !== 'unassigned' && match_status !== 'conflict' && match_status !== 'error'

type Mapping = 'existing' | 'new' | 'reset' | 'unassigned'

export function CreatorMapPopover({ title, accountId, suggestedName, disabled, canUnassign, groupSize, onSave }: {
  title: string; accountId: number; suggestedName?: string | null; disabled: boolean; canUnassign?: boolean
  groupSize?: number
  onSave: (override: ImportCreatorOverride, autoSelect: boolean) => void
}) {
  const [mode, setMode] = useState<Mapping>(suggestedName ? 'new' : 'existing')
  const [target, setTarget] = useState<number>()
  const [name, setName] = useState(suggestedName ?? '')
  const [autoSelect, setAutoSelect] = useState(true)
  const popover = useRef<HTMLDetailsElement>(null)
  const heading = useId()
  const override: ImportCreatorOverride | undefined = mode === 'reset' ? { reset: true } : mode === 'unassigned' ? { unassigned: true }
    : mode === 'existing' && target ? { creator_id: target } : mode === 'new' && name.trim() ? { create_name: name.trim() } : undefined
  const options = [
    ['existing', '选择已有博主'], ['new', '改名并新建本地博主'], ['reset', '恢复自动识别'],
    ...(canUnassign ? [['unassigned', '移到未分类']] : []),
  ] as [Mapping, string][]
  return <details className="popover creator-map-popover" ref={popover}
    onToggle={(event) => { if (event.currentTarget.open) event.currentTarget.querySelector<HTMLInputElement>('input[type=radio]:checked')?.focus() }}
    onKeyDown={(event) => {
      if (event.key !== 'Escape' || !event.currentTarget.open) return
      event.stopPropagation(); event.preventDefault()
      event.currentTarget.open = false
      event.currentTarget.querySelector('summary')?.focus()
    }}>
    <summary className="button small"><GitMerge size={14} />{title}</summary>
    <div className="popover-panel stack tight" role="dialog" aria-modal="false" aria-labelledby={heading}>
      <strong id={heading}>{title}</strong>
      <fieldset className="stack tight" disabled={disabled}>
        {options.map(([value, label]) => <label key={value} className="checkbox">
          <input type="radio" name={heading} checked={mode === value} onChange={() => setMode(value)} />{label}</label>)}
        {mode === 'existing' && <CreatorPicker accountId={accountId} value={target} onChange={setTarget} />}
        {mode === 'new' && <input aria-label="新博主名称" placeholder="输入博主名称" maxLength={256} value={name} onChange={(event) => setName(event.target.value)} />}
        {groupSize !== undefined && mode !== 'unassigned' && <label className="checkbox">
          <input type="checkbox" checked={autoSelect} onChange={(event) => setAutoSelect(event.target.checked)} />指定后自动勾选组内可导入作品</label>}
      </fieldset>
      <div className="row wrap"><button type="button" className="button primary small" disabled={disabled || !override} onClick={() => {
        if (!override) return
        onSave(override, autoSelect)
        if (popover.current) {
          popover.current.open = false
          popover.current.querySelector('summary')?.focus()
        }
      }}>{groupSize === undefined ? '应用' : `应用到 ${formatNumber(groupSize)} 件作品`}</button>
        <button type="button" className="button small" onClick={() => {
          if (popover.current) {
            popover.current.open = false
            popover.current.querySelector('summary')?.focus()
          }
        }}>取消</button></div>
    </div>
  </details>
}

type GroupActions = {
  query: ImportItemQuery; disabled: boolean; bulk: (data: ImportBulkSelectInput, query?: ImportItemQuery) => void
  candidate: (item: ImportItemView) => ReactNode
  remap: (data: ImportCreatorRemap) => void
}

function CreatorGroup({ group, groupSize, batch, query, disabled, bulk, remap, candidate }: GroupActions & {
  group: ImportCreatorGroup; groupSize: number; batch: ImportBatchView
}) {
  const unassigned = group.creator_action === 'unassigned'
  const [open, setOpen] = useState(unassigned)
  const [page, setPage] = useState(1)
  const section = useId()
  const groupKey = group.creator_group_key
  const name = unassigned ? '未分类' : group.target_creator_nickname ?? group.target_creator_name ?? '未命名博主'
  const selectable = group.items_total - group.items_conflict - group.items_error
  const selectedAll = selectable > 0 && group.items_selected === selectable
  const config = { ...query, creator_group_key: groupKey, page, page_size: 25 }
  const items = useResource(open ? JSON.stringify([batch.id, config]) : null,
    (signal) => listImportItems(batch.id, config, signal), `import:${batch.id}`)
  const last = Math.max(1, Math.ceil((items.data?.total ?? 0) / 25))
  return <section className={`panel stack tight import-creator-group ${unassigned ? 'is-unassigned' : ''}`} aria-labelledby={`${section}-title`}>
    <div className="spread wrap">
      <div className="row wrap">
        <input type="checkbox" aria-label={`选择「${name}」组的候选作品`} title={unassigned ? '请先指定博主' : '选择整组可导入作品'}
          ref={(input) => { if (input) input.indeterminate = group.items_selected > 0 && !selectedAll }}
          checked={selectedAll} disabled={disabled || unassigned || !selectable}
          onChange={(event) => bulk({ action: event.target.checked ? 'select_all' : 'deselect_all', creator_group_key: groupKey }, query)} />
        <button type="button" className="text-button import-group-expand" aria-expanded={open} aria-controls={section}
          onClick={() => setOpen(!open)}><ChevronDown size={16} /><strong id={`${section}-title`} className="break-text">{name}</strong></button>
        <Pill tone={unassigned ? 'warn' : group.creator_action === 'match_existing' ? 'ok' : 'progress'}>
          {unassigned ? '待指定博主' : group.creator_action === 'match_existing' ? '已匹配现有博主' : '将新建本地博主'}
        </Pill>
        {group.detected_sec_uids.length > 1 ? <small className="text-warn">此组有多个不同的 sec_uid，请核对作者归属。</small>
          : group.detected_sec_uids.length === 1 && <small className="muted">识别到作者标识</small>}
      </div>
      {batch.target_account_id && <CreatorMapPopover title={unassigned ? '指定博主' : '修改 / 映射'} accountId={batch.target_account_id}
        suggestedName={group.target_creator_name} disabled={disabled} canUnassign={!unassigned} groupSize={groupSize}
        onSave={(override, autoSelect) => remap({ source_group_key: groupKey, auto_select: autoSelect,
          ...('creator_id' in override ? { target_creator_id: override.creator_id } : override) })} />}
    </div>
    <p className="muted tabular-nums">{formatNumber(group.items_total)} 件作品 · 已选 {formatNumber(group.items_selected)}
      {group.items_attachable_duplicate > 0 && ` · ${formatNumber(group.items_attachable_duplicate)} 件重复作品可补挂博主归属`}
      {unassigned && ' · 指定博主后可勾选'}</p>
    <div id={section} hidden={!open}>
      {open && <div className="stack tight">
        <ErrorNotice error={items.error} retry={items.reload} />
        {items.loading && <p className="muted" role="status">正在读取组内候选作品…</p>}
        {items.data && (items.data.items.length > 0
          ? <ul className="import-candidates">{items.data.items.map(candidate)}</ul>
          : <p className="muted">此组当前页没有符合筛选条件的作品。</p>)}
        {items.data && page > last && <button type="button" className="button small fit" onClick={() => setPage(last)}>返回上一页</button>}
        {items.data && page <= last && <Pagination page={page} pageSize={25} total={items.data.total} onPage={setPage} />}
      </div>}
    </div>
  </section>
}

export function useImportCreatorGroups(batchId?: number) {
  return useResource(batchId === undefined ? null : String(batchId), async (signal) => {
    const first = await listImportCreatorGroups(batchId!, { page: 1, page_size: 100 }, signal)
    const rows = [...first.items]
    for (let next = 2; next <= Math.ceil(first.total / first.page_size); next += 1) {
      rows.push(...(await listImportCreatorGroups(batchId!, { page: next, page_size: 100 }, signal)).items)
    }
    return rows
  }, `import:${batchId}`)
}

export function ImportCreatorGroups({ batch, groups, disabled, query, candidate, bulk, remap }: GroupActions & {
  batch: ImportBatchView; groups: ImportCreatorGroup[]
}) {
  const [page, setPage] = useState(1)
  const pageSize = 25
  const filtered = Object.values(query).some((value) => value !== undefined && value !== '')
  const filteredCounts = useResource(filtered ? JSON.stringify([batch.id, query]) : null, async (signal) => {
    const counts = new Map<string, Pick<ImportCreatorGroup, 'items_total' | 'items_selected' | 'items_new' | 'items_merge' | 'items_duplicate' | 'items_conflict' | 'items_error' | 'items_attachable_duplicate'>>()
    let page = 1
    let total: number
    do {
      const result = await listImportItems(batch.id, { ...query, page, page_size: 100 }, signal)
      total = result.total
      for (const item of result.items) {
        if (!item.creator_group_key) continue
        const count = counts.get(item.creator_group_key) ?? { items_total: 0, items_selected: 0, items_new: 0, items_merge: 0, items_duplicate: 0, items_conflict: 0, items_error: 0, items_attachable_duplicate: 0 }
        count.items_total += 1
        count.items_selected += Number(item.selected && selectableCandidate(item))
        count.items_new += Number(item.match_status === 'new')
        count.items_merge += Number(item.match_status === 'merge_missing')
        count.items_duplicate += Number(item.match_status === 'duplicate_skip')
        count.items_conflict += Number(item.match_status === 'conflict')
        count.items_error += Number(item.match_status === 'error')
        count.items_attachable_duplicate += Number(item.match_status === 'duplicate_skip' && item.diff.will_attach_creator)
        counts.set(item.creator_group_key, count)
      }
      page += 1
    } while ((page - 1) * 100 < total)
    return counts
  }, `import:${batch.id}`)
  const counts = filteredCounts.data
  const groupTotals = new Map(groups.map((group) => [group.creator_group_key, group.items_total]))
  const rows = filtered ? groups.flatMap((group) => {
    const count = counts?.get(group.creator_group_key)
    return count ? [{ ...group, ...count }] : []
  }) : groups
  const existing = rows.filter(({ creator_action }) => creator_action === 'match_existing').length
  const fresh = rows.filter(({ creator_action }) => creator_action === 'create_local').length
  const last = Math.max(1, Math.ceil(rows.length / pageSize))
  const activePage = Math.min(last, page)
  return <div className="stack" aria-label="按博主审阅候选作品">
    <ErrorNotice error={filteredCounts.error} retry={filteredCounts.reload} />
    {filteredCounts.loading && <p className="muted" role="status">正在读取博主分组…</p>}
    {(!filtered || counts) && <p className="muted tabular-nums">识别出 {existing + fresh} 位博主 · 匹配已有 {existing} 位 · 将新建 {fresh} 位
      {rows.some((group) => group.creator_action === 'unassigned') && ` · 未分类 ${formatNumber(rows.filter((group) => group.creator_action === 'unassigned').reduce((sum, group) => sum + group.items_total, 0))} 件`}</p>}
    {(!filtered || counts) && !rows.length && <p className="muted">{filtered ? '没有符合筛选条件的博主分组。' : '未识别到博主分组。'}</p>}
    {rows.slice((activePage - 1) * pageSize, activePage * pageSize).map((group) =>
      <CreatorGroup key={JSON.stringify([group.creator_group_key, query])} groupSize={groupTotals.get(group.creator_group_key) ?? group.items_total}
        {...{ batch, group, disabled, query, candidate, bulk, remap }} />)}
    <Pagination page={activePage} pageSize={pageSize} total={rows.length} onPage={setPage} />
  </div>
}

export function ImportCreatorReviewConfig({ batch, disabled, onSave }: {
  batch: ImportBatchView; disabled: boolean; onSave: (patch: ImportCreatorConfigPatch) => void
}) {
  const [strategy, setStrategy] = useState<ImportCreatorStrategy>(batch.creator_strategy ?? 'auto_dir')
  const [defaultCreator, setDefaultCreator] = useState<{ id?: number; name?: string }>({
    id: batch.default_creator_id ?? undefined, name: batch.default_creator_name ?? undefined,
  })
  const [clear, setClear] = useState(false)
  const [strip, setStrip] = useState(batch.strip_upload_root == null ? '' : String(batch.strip_upload_root))
  const [open, setOpen] = useState(false)
  return <div className="stack tight">
    <div className="row wrap"><span className="muted">分类方式 · {batch.creator_strategy === 'single_creator' ? '整批归入单个博主' : '按一级子目录识别博主'}</span>
      <button type="button" className="button small" aria-expanded={open} onClick={() => setOpen(!open)}>调整分类方式</button></div>
    {open && <fieldset className="stack tight import-review-config" disabled={disabled}>
      <div className="segmented import-strategy" role="group" aria-label="重新分类方式">
        <button type="button" className={strategy === 'auto_dir' ? 'selected' : ''} aria-pressed={strategy === 'auto_dir'} onClick={() => setStrategy('auto_dir')}>按一级子目录识别</button>
        <button type="button" className={strategy === 'single_creator' ? 'selected' : ''} aria-pressed={strategy === 'single_creator'} onClick={() => setStrategy('single_creator')}>整批归入单个博主</button>
      </div>
      {strategy === 'single_creator' ? <ImportDefaultCreator accountId={batch.target_account_id ?? undefined}
        value={defaultCreator} onChange={setDefaultCreator} /> : batch.mode === 'upload' &&
        <label className="field">上传根目录<select value={strip} onChange={(event) => setStrip(event.target.value)}>
          <option value="">自动判断</option><option value="true">忽略最外层目录</option><option value="false">保留最外层目录</option>
        </select></label>}
      <label className="checkbox"><input type="checkbox" checked={clear} onChange={(event) => setClear(event.target.checked)} />清除已手动指定的博主归属</label>
      <button type="button" className="button primary small fit" disabled={strategy === 'single_creator' && !defaultCreator.id && !defaultCreator.name?.trim()}
        onClick={() => onSave({ creator_strategy: strategy, clear_item_overrides: clear,
          default_creator_id: strategy === 'single_creator' ? defaultCreator.id ?? null : null,
          default_creator_name: strategy === 'single_creator' ? defaultCreator.name?.trim() || null : null,
          ...(batch.mode === 'upload' && { strip_upload_root: strategy === 'auto_dir' && strip ? strip === 'true' : null }),
        })}>重新分类</button>
    </fieldset>}
  </div>
}

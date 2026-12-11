import { RefreshCw, Search, Trash2 } from 'lucide-react'
import { useCallback, useState } from 'react'
import { ApiError } from '../../api/client'
import { bulkSelectImportItems, cancelImportBatch, commitImportBatch, listImportItems, patchImportItem, remapImportCreatorGroup, startDirectoryScan, updateImportCreatorConfig } from '../../api/endpoints'
import type { ImportBatchView, ImportBulkSelectInput, ImportFormat, ImportItemPatch, ImportItemQuery, ImportMatchFilter } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useDebounce } from '../../hooks/useDebounce'
import { useResource } from '../../hooks/useResource'
import { invalidate } from '../../stores/updates'
import { formatNumber } from '../../utils/format'
import { errorText, importFormatLabels } from '../../utils/labels'
import { Disclosure } from '../Disclosure'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, EmptyState, ErrorNotice, Pagination, Time } from '../ui'
import { BatchIdentity, ImportConfirmation, ImportMessages, ImportSafetyNote } from './ImportBatchPanels'
import { ImportCandidate, selectableCandidate } from './ImportCandidate'
import { ImportCreatorGroups, ImportCreatorReviewConfig, useImportCreatorGroups } from './ImportCreatorGroups'
import type { CandidateDraft } from './ImportCandidate'

type MatchTab = Extract<ImportMatchFilter, 'importable' | 'new' | 'merge_missing' | 'duplicate_skip' | 'issue'>
const tabs: { value: MatchTab | ''; label: string; count: (batch: ImportBatchView) => number }[] = [
  { value: '', label: '全部', count: (batch) => batch.items_total },
  { value: 'importable', label: '可导入', count: (batch) => batch.items_new + batch.items_merge },
  { value: 'new', label: '新建', count: (batch) => batch.items_new },
  { value: 'merge_missing', label: '合并补全', count: (batch) => batch.items_merge },
  { value: 'duplicate_skip', label: '重复跳过', count: (batch) => batch.items_duplicate },
  { value: 'issue', label: '异常', count: (batch) => batch.items_conflict + batch.items_error },
]
const pageSizes = [25, 50, 100]

export function ImportPreview({ batch, onBatch }: { batch: ImportBatchView; onBatch: (batch: ImportBatchView) => void }) {
  const { notify, writePause } = useVault()
  const [match, setMatch] = useState<MatchTab | ''>('')
  const [format, setFormat] = useState<ImportFormat | ''>('')
  const [search, setSearch] = useState('')
  const [editedOnly, setEditedOnly] = useState(false)
  const [pageSize, setPageSize] = useState(25)
  const [page, setPage] = useState(1)
  const [drafts, setDrafts] = useState<Record<number, CandidateDraft>>({})
  const [patchErrors, setPatchErrors] = useState<Record<number, unknown>>({})
  const creatorMode = batch.target_mode === 'creator'
  const [grouped, setGrouped] = useState(creatorMode)
  const [attachDuplicate, setAttachDuplicate] = useState(creatorMode)
  const [confirm, setConfirm] = useState<'discard' | 'commit' | 'rescan'>()
  const action = useAction()
  const query = useDebounce(search.trim(), 280)
  const topic = `import:${batch.id}`
  const filters = { match_status: match || undefined, detected_format: format || undefined, q: query || undefined, edited_only: editedOnly || undefined }
  const list = useResource(grouped ? null : JSON.stringify([batch.id, filters, page, pageSize]), (signal) =>
    listImportItems(batch.id, { ...filters, page, page_size: pageSize }, signal), topic)
  const groups = useImportCreatorGroups(creatorMode ? batch.id : undefined)
  const selectedGroups = groups.data?.filter((group) => group.creator_action !== 'unassigned'
    && (attachDuplicate ? group.items_selected : group.items_selected_importable) > 0)
  const selectedNewGroups = selectedGroups?.filter((group) => group.creator_action === 'create_local').length
  const selected = useResource(String(batch.id), async (signal) => {
    const count = (match_status: MatchTab) => listImportItems(batch.id, { match_status, selected: true, page_size: 1 }, signal)
    const [created, merged, duplicate] = await Promise.all([count('new'), count('merge_missing'), count('duplicate_skip')])
    return { created: created.total, merged: merged.total, duplicate: duplicate.total }
  }, topic)
  const items = list.data?.items ?? []
  const pageItems = items.filter(selectableCandidate)
  const pageSelected = pageItems.filter((item) => item.selected).length
  const allChecked = pageSelected > 0 && pageSelected === pageItems.length
  const indeterminate = useCallback((element: HTMLInputElement | null) => {
    if (element) element.indeterminate = pageSelected > 0 && !allChecked
  }, [allChecked, pageSelected])
  const dirty = Object.keys(drafts).length > 0
  const disableSelection = action.pending || list.loading
  const stats = selected.data
  const last = list.data ? Math.max(1, Math.ceil(list.data.total / pageSize)) : page
  const hasFilter = match || format || query || editedOnly

  function refresh() {
    invalidate('imports', topic)
  }

  function setDraft(id: number, draft?: CandidateDraft) {
    setDrafts((current) => {
      const next = { ...current }
      if (draft) next[id] = draft
      else delete next[id]
      return next
    })
    setPatchErrors((current) => {
      if (!Object.hasOwn(current, id)) return current
      const next = { ...current }
      delete next[id]
      return next
    })
  }

  async function withFeedback(message: string, operation: () => Promise<void>) {
    try {
      await operation()
    } catch (error) {
      const detail = error instanceof ApiError ? errorText(error.code, error.message) : '请稍后重试。'
      notify(`${message} · ${detail}`, 'danger')
      throw error
    }
  }

  function patchCandidate(id: number, patch: ImportItemPatch) {
    const metadataEdit = Boolean(patch.overrides || patch.reset_overrides)
    const editing = metadataEdit || Boolean(patch.creator_override)
    void action.run(async () => {
      if (editing) setPatchErrors((current) => ({ ...current, [id]: undefined }))
      try {
        await withFeedback(editing ? '保存修正失败' : '更新候选选择失败', async () => {
          const updated = await patchImportItem(batch.id, id, patch)
          list.mutate((current) => ({ ...current, items: current.items.map((row) => row.id === id ? updated : row) }))
          if (metadataEdit) setDraft(id)
          refresh()
        })
      } catch (error) {
        if (!editing) throw error
        setPatchErrors((current) => ({ ...current, [id]: error }))
      }
    })
  }

  function bulk(input: ImportBulkSelectInput, selectionQuery?: ImportItemQuery) {
    void action.run(() => withFeedback('更新候选选择失败', async () => {
      try {
        if (!selectionQuery?.edited_only) {
          const result = await bulkSelectImportItems(batch.id, { ...input,
            match_status: selectionQuery?.match_status, detected_format: selectionQuery?.detected_format, q: selectionQuery?.q })
          onBatch(result.batch)
          return
        }
        const ids: number[] = []
        let page = 1
        let total: number
        do {
          const result = await listImportItems(batch.id, { ...selectionQuery, creator_group_key: input.creator_group_key, page, page_size: 100 })
          total = result.total
          ids.push(...result.items.map(({ id }) => id))
          page += 1
        } while ((page - 1) * 100 < total)
        for (let offset = 0; offset < ids.length; offset += 500) {
          const result = await bulkSelectImportItems(batch.id, { action: input.action, item_ids: ids.slice(offset, offset + 500) })
          onBatch(result.batch)
        }
      } finally {
        refresh()
      }
    }))
  }

  function begin() {
    if (!batch.items_selected || action.pending || writePause) return
    if (dirty) setConfirm('commit')
    else void action.run(commit)
  }

  const commit = () => withFeedback('开始导入失败', async () => {
    onBatch(await commitImportBatch(batch.id, creatorMode ? { attach_creator_on_duplicate: attachDuplicate }
      : { attach_relation_on_duplicate: Boolean(stats?.duplicate && attachDuplicate) }))
  })
  const rescan = () => withFeedback('重新扫描失败', async () => {
    onBatch(await startDirectoryScan({ subpath: batch.source_subpath ?? '', recursive: batch.recursive, note: batch.note,
      ...(creatorMode && { target_mode: batch.target_mode, target_account_id: batch.target_account_id, creator_strategy: batch.creator_strategy,
        default_creator_id: batch.default_creator_id, default_creator_name: batch.default_creator_name }),
    }))
  })

  const renderCandidate = (item: NonNullable<typeof list.data>['items'][number]) => <ImportCandidate key={item.id} item={item}
    draft={drafts[item.id]} disabled={action.pending} patchError={patchErrors[item.id]} creatorAccountId={batch.target_account_id ?? undefined}
    onDraft={(draft) => setDraft(item.id, draft)} onPatch={(patch) => patchCandidate(item.id, patch)} />

  return <section className="stack import-preview" aria-label="预检审阅">
    <div className="panel stack">
      <div className="panel-heading">
        <BatchIdentity batch={batch} />
        <div className="row wrap">
          {batch.mode === 'directory' && <button type="button" className="button small" disabled={action.pending || !!writePause}
            title={writePause?.message} onClick={() => {
            if (dirty) setConfirm('rescan')
            else void action.run(rescan)
          }}><RefreshCw size={15} />重新扫描</button>}
          <button type="button" className="button small" disabled={action.pending} onClick={() => setConfirm('discard')}><Trash2 size={15} />丢弃批次</button>
        </div>
      </div>
      <p className="muted tabular-nums">扫描 {formatNumber(batch.scanned_entries)} 项 · 识别 {formatNumber(batch.scanned_files)} 个文件 · 忽略 {formatNumber(batch.ignored_files)} 个 · {formatNumber(batch.items_total)} 个候选
        {batch.expires_at && <> · 暂存至 <Time value={batch.expires_at} /></>}</p>
      {batch.preview_truncated && <Disclosure variant="subtle" tone="warn" title="预检只包含已扫描到的文件" lazy>
        <p>{batch.truncation_reason ? errorText(batch.truncation_reason, batch.truncation_reason) : '其余文件未纳入本次预检。'}</p>
      </Disclosure>}
      <ImportMessages warnings={batch.warnings} errorCode={batch.error_code} errorMessage={batch.error_message} />
    </div>
    <div className="panel stack import-review-controls">
      {creatorMode && <>
        <ImportCreatorReviewConfig key={JSON.stringify([batch.creator_strategy, batch.default_creator_id, batch.default_creator_name, batch.strip_upload_root])}
          batch={batch} disabled={action.pending} onSave={(patch) => void action.run(() => withFeedback('重新分类失败', async () => {
            onBatch(await updateImportCreatorConfig(batch.id, patch))
            refresh()
          }))} />
        <div className="segmented fit" role="group" aria-label="候选作品显示方式">
          <button type="button" className={grouped ? 'selected' : ''} aria-pressed={grouped} onClick={() => setGrouped(true)}>按博主分组</button>
          <button type="button" className={!grouped ? 'selected' : ''} aria-pressed={!grouped} onClick={() => setGrouped(false)}>平铺列表</button>
        </div>
      </>}
      <div className="segmented import-match-tabs" role="group" aria-label="匹配状态">
        {tabs.map(({ value, label, count }) => <button key={value} type="button" className={match === value ? 'selected' : ''}
          aria-pressed={match === value} onClick={() => { setMatch(value); setPage(1) }}>
          {label} <span className="tabular-nums">{formatNumber(count(batch))}</span>
        </button>)}
      </div>
      <div className="row wrap">
        <label className="search-box import-search"><Search size={16} /><input type="search" maxLength={256} value={search}
          aria-label="搜索导入候选" placeholder="搜索标题、作者、路径或作品 ID…" onChange={(event) => { setSearch(event.target.value); setPage(1) }} /></label>
        <select aria-label="格式来源" value={format} onChange={(event) => { setFormat(event.target.value as ImportFormat | ''); setPage(1) }}>
          <option value="">全部格式</option>
          {Object.entries(importFormatLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <label className="checkbox"><input type="checkbox" checked={editedOnly} onChange={(event) => { setEditedOnly(event.target.checked); setPage(1) }} />仅看已修正</label>
      </div>
      <div className="spread wrap import-selection-controls">
        {!grouped && <label className="checkbox"><input ref={indeterminate} type="checkbox" checked={allChecked} disabled={disableSelection || !pageItems.length}
          onChange={(event) => bulk({ action: event.target.checked ? 'select_all' : 'deselect_all', item_ids: pageItems.map(({ id }) => id) })} />
          本页全选 <span className="muted tabular-nums">({formatNumber(pageSelected)}/{formatNumber(pageItems.length)})</span>
        </label>}
        <div className="row wrap">
          <button type="button" className="button small" disabled={action.pending || batch.items_new + batch.items_merge === 0}
            onClick={() => bulk({ action: 'select_importable' })}>全选可导入</button>
          <button type="button" className="button small" disabled={action.pending || !batch.items_selected} onClick={() => bulk({ action: 'deselect_all' })}>取消全选</button>
        </div>
      </div>
    </div>
    <ErrorNotice error={action.error ?? list.error ?? selected.error ?? groups.error} retry={list.error || selected.error || groups.error ? refresh : undefined} />
    {grouped && groups.loading && <p className="muted" role="status">正在读取博主分组…</p>}
    {grouped && groups.data && <ImportCreatorGroups batch={batch} groups={groups.data} disabled={action.pending} query={filters} candidate={renderCandidate} bulk={bulk}
      remap={(data) => void action.run(() => withFeedback('更改博主归属失败', async () => {
        onBatch(await remapImportCreatorGroup(batch.id, data))
        refresh()
      }))} />}
    {list.loading && <p className="muted" role="status">正在读取候选作品…</p>}
    {list.data && (items.length ? <ul className="import-candidates">
      {items.map(renderCandidate)}
    </ul> : <EmptyState title={page > last ? '当前页已无候选作品' : hasFilter ? '没有符合筛选条件的候选作品' : '未识别到候选作品'}
      action={page > last ? <button type="button" className="button" onClick={() => setPage(last)}>返回上一页</button> : undefined}>
      {page <= last && (hasFilter ? '可调整状态、来源格式或搜索词。' : '请检查来源是否包含支持的媒体或元数据。')}
    </EmptyState>)}
    {list.data && page <= last && <Pagination page={page} pageSize={pageSize} total={list.data.total} sizes={pageSizes}
      onPage={setPage} onSize={(size) => { setPageSize(size); setPage(1) }} />}
    <div className="import-sticky-bar glass-elevated">
      <div className="stack tight">
        <strong className="tabular-nums">已选 {formatNumber(batch.items_selected)} 个 · 新建 {formatNumber(stats?.created)} · 合并 {formatNumber(stats?.merged)}
          {!!stats?.duplicate && ` · 重复 ${formatNumber(stats.duplicate)}`} · <Bytes value={batch.bytes_total} />
          {creatorMode && <> · 归入 {formatNumber(selectedGroups?.length)} 位博主（新建 {formatNumber(selectedNewGroups)}）</>}</strong>
        {creatorMode && batch.items_unassigned_creator > 0 && <small className="text-warn">
          {formatNumber(batch.items_unassigned_creator)} 个未分类作品不会导入，可在「未分类」组指定博主
        </small>}
        <ImportSafetyNote />
      </div>
      <div className="row wrap">
        {(creatorMode || Boolean(stats?.duplicate)) && <label className="checkbox">
          <input type="checkbox" checked={attachDuplicate} onChange={(event) => setAttachDuplicate(event.target.checked)} />{creatorMode ? '为重复作品补挂博主归属' : '为重复作品补记本地导入来源'}
        </label>}
        <button type="button" className="button primary" disabled={action.pending || !batch.items_selected || !!writePause}
          title={writePause?.message} onClick={begin}>开始导入 ({formatNumber(batch.items_selected)})</button>
        {!batch.items_selected && <small className="text-warn">请先勾选要导入的作品。</small>}
      </div>
    </div>
    {confirm === 'discard' && <ImportConfirmation title="丢弃导入批次" label="丢弃批次"
      description="暂存文件和本次预检将停止用于导入。服务器来源文件与已归档作品会继续保留。"
      onClose={() => setConfirm(undefined)} onConfirm={() => withFeedback('丢弃批次失败', async () => onBatch(await cancelImportBatch(batch.id)))} />}
    {confirm === 'commit' && <ImportConfirmation title="还有未保存的修正" label="按已保存值导入" primary
      description="本次导入将使用服务器已保存的修正。可返回预检保存表单后再开始。"
      blockedReason={writePause?.message} onClose={() => setConfirm(undefined)} onConfirm={commit} />}
    {confirm === 'rescan' && <ImportConfirmation title="还有未保存的修正" label="开始重新扫描" primary
      description="重新扫描将创建新批次。当前批次中未保存的表单内容会清空。"
      blockedReason={writePause?.message} onClose={() => setConfirm(undefined)} onConfirm={rescan} />}
  </section>
}

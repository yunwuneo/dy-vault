import { ArrowRight, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { cancelImportBatch, deleteImportBatch, listImportItems, triggerUploadScan } from '../../api/endpoints'
import type { ImportBatchView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { withAccountParam } from '../../utils/accounts'
import { formatDuration, formatNumber } from '../../utils/format'
import { importBatchLabels, importCommitLabels, importFinished, importStageLabels, statusTone } from '../../utils/labels'
import { creatorHref } from '../creators/creatorStatus'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, EmptyState, ErrorNotice, Pagination, Pill, ProgressBar, Time } from '../ui'
import { BatchIdentity, hasImportResults, ImportConfirmation, ImportMessages, ImportWorkIcon, useImportProgress } from './ImportBatchPanels'

type BatchActionProps = { batch: ImportBatchView; onBatch: (batch: ImportBatchView) => void }

import { ImportCreatorResults } from './ImportCreatorResults'

export function ImportScanning({ batch, onBatch }: BatchActionProps) {
  const current = useImportProgress(batch)
  const cancel = useAction()
  const stage = current.current_stage
  return <section className="panel stack" aria-label="扫描识别进度">
    <BatchIdentity batch={batch} title="正在扫描与识别" />
    <ProgressBar label="扫描识别进度" value={null} />
    <div className="spread wrap">
      <p className="muted tabular-nums">{stage ? importStageLabels[stage] ?? stage : '正在读取来源'}
        {' · '}已扫描 {formatNumber(current.scanned_entries)} 项 · {formatNumber(current.scanned_files)} 个文件
        {current.ignored_files > 0 && ` · 忽略 ${formatNumber(current.ignored_files)} 个`}</p>
      <button type="button" className="button" disabled={cancel.pending} onClick={() => void cancel.run(async () => onBatch(await cancelImportBatch(batch.id)))}>取消扫描</button>
    </div>
    <p className="muted break-text">{current.current_label ?? (batch.mode === 'directory' ? `/import${batch.source_subpath ? `/${batch.source_subpath}` : ''}` : '已上传文件')}</p>
    <ErrorNotice error={cancel.error} />
  </section>
}

export function StagedUpload({ batch, onBatch }: BatchActionProps) {
  const { notify, writePause } = useVault()
  const action = useAction()
  const [canceling, setCanceling] = useState(false)
  return <section className="panel stack">
    <BatchIdentity batch={batch} title="已暂存的上传批次" />
    <p className="muted">可以识别服务器已接收的文件，或取消批次后重新选择本地文件。</p>
    {batch.expires_at && <p className="muted">暂存至 <Time value={batch.expires_at} /></p>}
    <ErrorNotice error={action.error} />
    <div className="row wrap">
      <button type="button" className="button primary" disabled={action.pending || !batch.uploaded_files || !!writePause} title={writePause?.message}
        onClick={() => void action.run(async () => onBatch(await triggerUploadScan(batch.id)))}>识别已接收的文件</button>
      <button type="button" className="button" disabled={action.pending} onClick={() => setCanceling(true)}>取消上传</button>
    </div>
    {canceling && <ImportConfirmation title="取消上传" label="取消上传" description="服务将清理本批次的暂存文件。"
      onClose={() => setCanceling(false)} onConfirm={async () => {
        onBatch(await cancelImportBatch(batch.id))
        notify('上传已取消', 'neutral')
      }} />}
  </section>
}

function ExecutionProgress({ batch }: { batch: ImportBatchView }) {
  const current = useImportProgress(batch)
  const terminal = importFinished(batch.status)
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (terminal) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [terminal])
  const elapsed = batch.started_at
    ? (batch.finished_at ? Date.parse(batch.finished_at) : now) - Date.parse(batch.started_at)
    : 0
  const ratio = batch.items_selected ? current.items_processed / batch.items_selected : null
  const stage = current.current_stage
  const counters = [
    { label: '新建成功', value: current.items_imported },
    { label: '合并补全', value: current.items_merged },
    { label: '重复/跳过', value: current.items_skipped },
    { label: '失败', value: current.items_failed, danger: current.items_failed > 0 },
  ]
  return <>
    {!terminal && <div className="stack tight">
      <div className="spread wrap">
        <p className="muted break-text">{stage ? importStageLabels[stage] ?? stage : importBatchLabels[current.status]}
          {current.current_label && ` · ${current.current_label}`}</p>
        <span className="mono">{formatDuration(elapsed) || '00:00'}</span>
      </div>
      <ProgressBar label="导入进度" value={ratio} />
      <p className="muted tabular-nums">已处理 {formatNumber(current.items_processed)} / {formatNumber(batch.items_selected)} 个
        {batch.bytes_total > 0 && <> · <Bytes value={current.bytes_copied} /> / <Bytes value={batch.bytes_total} /></>}</p>
    </div>}
    {(!terminal || hasImportResults(current)) && <dl className="import-result-counts">
      {counters.map(({ label, value, danger }) => <div key={label}><dt>{label}</dt>
        <dd className={danger ? 'tabular-nums text-danger' : 'tabular-nums'}>{formatNumber(value)}</dd>
      </div>)}
    </dl>}
    {terminal && <p className="muted">结束于 <Time value={batch.finished_at} />{elapsed > 0 && <> · 耗时 <span className="mono">{formatDuration(elapsed) || '00:00'}</span></>}</p>}
  </>
}

function ImportResults({ batch, active }: { batch: ImportBatchView; active: boolean }) {
  const [onlyFailures, setOnlyFailures] = useState(false)
  const [page, setPage] = useState(1)
  const result = useResource(JSON.stringify([batch.id, active, onlyFailures, page]), (signal) => listImportItems(batch.id, {
    page, page_size: 25, selected: true, commit_status: onlyFailures ? 'failed' : undefined,
  }, signal), `import:${batch.id}`)
  const { reload } = result
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => { if (!document.hidden) reload() }, 4000)
    return () => clearInterval(timer)
  }, [active, reload])
  return <section className="panel stack" aria-label="导入结果明细">
    <div className="panel-heading"><h2>结果明细</h2>
      <label className="checkbox"><input type="checkbox" checked={onlyFailures} onChange={(event) => { setOnlyFailures(event.target.checked); setPage(1) }} />仅看失败</label>
    </div>
    <ErrorNotice error={result.error} retry={reload} />
    {result.loading && <p className="muted" role="status">正在载入结果…</p>}
    {result.data && (result.data.items.length ? <ul className="import-result-list">
      {result.data.items.map((item) => <li key={item.id} className="import-result-row">
        <ImportWorkIcon type={item.work_type} />
        <div className="stack tight">
          {item.committed_work_id !== null
            ? <Link className="text-button fit break-text" to={`/works/${item.committed_work_id}`}>{item.display_title || item.group_key} →</Link>
            : <strong className="break-text">{item.display_title || item.group_key}</strong>}
          <small className="muted break-text">{item.author_nickname || '未知作者'}{item.effective_aweme_id && <> · <code>{item.effective_aweme_id}</code></>}</small>
          <ImportMessages warnings={item.warnings} errorCode={item.error_code} errorMessage={item.error_message} />
        </div>
        <Pill tone={statusTone(item.commit_status)}>{importCommitLabels[item.commit_status]}</Pill>
      </li>)}
    </ul> : <EmptyState title={onlyFailures ? '暂无失败项' : '暂无选中的候选作品'} />)}
    {result.data && <Pagination page={page} pageSize={25} total={result.data.total} onPage={setPage} />}
  </section>
}

export function ImportExecution({ batch, onBatch, onNew, backgroundPath }: BatchActionProps & { onNew: () => void; backgroundPath: string }) {
  const terminal = importFinished(batch.status)
  const withoutResults = terminal && !hasImportResults(batch)
  const emptyResultTitles = {
    expired: batch.started_at ? '预检已过期' : '上传暂存已过期',
    canceled: '批次已取消',
    failed: batch.items_total > 0 ? '导入失败' : '识别失败',
  }
  const phaseTitle = batch.status === 'expired' || batch.status === 'canceled' || batch.status === 'failed'
    ? emptyResultTitles[batch.status] : '导入结果'
  const title = withoutResults ? phaseTitle : terminal ? '导入结果' : '导入执行'
  const [confirm, setConfirm] = useState<'cancel' | 'delete'>()
  const committed = batch.committed_creators ?? []
  const onlyCreator = committed.length === 1 ? committed[0] : undefined
  return <section className="stack" aria-label="导入与结果">
    <div className="panel stack">
      <BatchIdentity batch={batch} title={title} />
      <ExecutionProgress key={batch.id} batch={batch} />
      <ImportMessages warnings={batch.warnings} errorCode={batch.error_code} errorMessage={batch.error_message} />
      {terminal ? <div className="row wrap">
        {committed.length > 0 ? <Link className={withoutResults ? 'button' : 'button primary'}
          to={onlyCreator ? creatorHref(onlyCreator.id) : withAccountParam('/creators', batch.target_account_id ?? undefined)}>
          {onlyCreator ? `前往博主「${onlyCreator.nickname}」` : '前往博主列表'}<ArrowRight size={16} /></Link>
          : <Link className={withoutResults ? 'button' : 'button primary'} to="/?source=local_import">前往作品库查看本地导入<ArrowRight size={16} /></Link>}
        {committed.length > 0 && <Link className="button" to="/?source=local_import">前往作品库查看本地导入<ArrowRight size={16} /></Link>}
        <button className={withoutResults ? 'button primary' : 'button'} type="button" onClick={onNew}><Plus size={16} />继续导入新批次</button>
        <button type="button" className="button" onClick={() => setConfirm('delete')}><Trash2 size={15} />删除批次记录</button>
      </div> : <div className="row wrap">
        <Link className="button" to={backgroundPath}>后台继续</Link>
        <button type="button" className="button" onClick={() => setConfirm('cancel')}>取消导入</button>
      </div>}
    </div>
    {terminal && <ImportCreatorResults batch={batch} />}
    {!withoutResults && (batch.items_selected > 0 || batch.items_processed > 0) && <ImportResults batch={batch} active={!terminal} />}
    {confirm === 'cancel' && <ImportConfirmation title="取消本次导入" label="取消导入"
      description="服务会停止处理剩余候选，已完成的归档将保留。"
      onClose={() => setConfirm(undefined)} onConfirm={async () => onBatch(await cancelImportBatch(batch.id))} />}
    {confirm === 'delete' && <ImportConfirmation title="删除导入批次记录" label="删除记录"
      description="删除此批次和候选明细记录，不删除已入库作品或媒体。"
      onClose={() => setConfirm(undefined)} onConfirm={async () => { await deleteImportBatch(batch.id); onNew() }} />}
  </section>
}

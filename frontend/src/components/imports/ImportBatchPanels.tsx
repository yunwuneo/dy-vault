import { Check, FileVideo, Images, Image, File } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { listImportBatches } from '../../api/endpoints'
import type { ImportBatchView, ImportProgressEvent, WorkType } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { onStream } from '../../stores/updates'
import { formatNumber } from '../../utils/format'
import { errorText, importBatchLabels, importFinished, importModeLabels, statusTone } from '../../utils/labels'
import { Disclosure } from '../Disclosure'
import { Bytes, CopyButton, Dialog, ErrorNotice, Pill, Time } from '../ui'

const steps = ['选择来源', '预检审阅', '导入与结果']
const typeIcons = { video: FileVideo, image_album: Images, live_album: Image, unknown: File }

export function ImportWorkIcon({ type }: { type: WorkType }) {
  const Icon = typeIcons[type]
  return <span className="import-work-icon"><Icon size={18} aria-hidden="true" /></span>
}

export function ImportSteps({ step }: { step: number }) {
  return <ol className="ingest-steps import-steps" aria-label="导入流程">
    {steps.map((label, index) => <li key={label} className={index <= step ? 'reached' : ''}
      aria-current={index === step ? 'step' : undefined}><span>{index < step ? <Check size={14} /> : index + 1}</span>{label}</li>)}
  </ol>
}

export function hasImportResults(batch: ImportBatchView) {
  return batch.items_imported + batch.items_merged + batch.items_skipped + batch.items_failed > 0
}

export function BatchStatus({ batch }: { batch: ImportBatchView }) {
  return <Pill tone={batch.status === 'preview_ready' ? 'warn' : statusTone(batch.status)} dot>{importBatchLabels[batch.status]}</Pill>
}

export function BatchIdentity({ batch, title }: { batch: ImportBatchView; title?: string }) {
  return <div className="stack tight">
    <div className="row wrap"><h2>{title ?? `批次 #${batch.id}`}</h2><BatchStatus batch={batch} /></div>
    <p className="muted break-text">
      {title && <span className="mono">#{batch.id} · </span>}{importModeLabels[batch.mode]}
      {batch.mode === 'directory' ? <> · <code>/import{batch.source_subpath ? `/${batch.source_subpath}` : ''}</code></>
        : <> · {formatNumber(batch.uploaded_files)} 个文件 · <Bytes value={batch.uploaded_bytes} /></>}
      {batch.note && ` · ${batch.note}`}
    </p>
  </div>
}

export function ImportMessages({ warnings, errorCode, errorMessage }: {
  warnings: string[]; errorCode?: string | null; errorMessage?: string | null
}) {
  const readable = errorMessage && /\p{Script=Han}/u.test(errorMessage) && (!errorCode || !errorMessage.includes(errorCode))
  const message = errorCode ? errorText(errorCode, readable ? errorMessage : '导入遇到问题，请查看详情。') : errorMessage
  return <>
    {message && <div className="notice tone-danger">
      <div role="alert">{message}</div>
      {errorCode && <Disclosure key={errorCode} title="详情" variant="inline" className="error-details" lazy>
        <div className="stack tight">
          <div className="row wrap"><small className="mono error-code">错误码：{errorCode}</small>
            <CopyButton value={errorCode} label="复制错误码" iconOnly /></div>
          {errorMessage && errorMessage !== message && <p className="break-text">{errorMessage}</p>}
        </div>
      </Disclosure>}
    </div>}
    {warnings.length > 0 && <Disclosure variant="subtle" tone="warn" title="告警" meta={`${formatNumber(warnings.length)} 条`} lazy>
      <ul className="import-warnings">{warnings.map((warning, index) => <li key={`${index}:${warning}`} className="break-text">{errorText(warning, warning)}</li>)}</ul>
    </Disclosure>}
  </>
}

export function ImportConfirmation({ title, description, label, onClose, onConfirm, primary, blockedReason }: {
  title: string; description: string; label: string; onClose: () => void; onConfirm: () => Promise<void>; primary?: boolean; blockedReason?: string
}) {
  const action = useAction()
  return <Dialog title={title} onClose={onClose} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <p>{description}</p>
      {blockedReason && <p className="notice tone-warn" role="status">{blockedReason}</p>}
      <ErrorNotice error={action.error} />
      <div className="actions wrap">
        <button type="button" className="button" disabled={action.pending} onClick={onClose}>返回</button>
        <button type="button" className={`button ${primary ? 'primary' : 'danger'}`} disabled={action.pending || !!blockedReason}
          title={blockedReason} onClick={() => void action.run(async () => {
          await onConfirm()
          onClose()
        })}>{action.pending ? '正在处理…' : label}</button>
      </div>
    </div>
  </Dialog>
}

export function ImportHistoryPanel({ batchId, collapsed, disabled }: {
  batchId?: number; collapsed: boolean; disabled: boolean
}) {
  const [page, setPage] = useState(1)
  const history = useResource(`import-history:${page}`, (signal) => listImportBatches({ page, page_size: 12 }, signal), 'imports')
  const last = history.data ? Math.max(1, Math.ceil(history.data.total / history.data.page_size)) : 1
  return <Disclosure variant="panel" title="最近导入批次" className="import-history" defaultOpen={!collapsed} lazy>
    <div className="stack">
      <ErrorNotice error={history.error} retry={history.reload} />
      {history.loading && <p className="muted" role="status">正在读取最近批次…</p>}
      {history.data && (history.data.items.length ? <ul className="import-history-list">
        {history.data.items.map((batch) => <li className="import-history-row" key={batch.id}>
          <div className="stack tight">
            {disabled ? <strong>批次 #{batch.id}</strong> : <Link className="text-button fit" to={`/import?mode=${batch.mode === 'directory' ? 'scan' : 'upload'}&batch=${batch.id}`}
              aria-current={batchId === batch.id ? 'page' : undefined}>批次 #{batch.id}</Link>}
            <small className="muted break-text">{importModeLabels[batch.mode]}
              {batch.mode === 'directory' && <> · <code>/import{batch.source_subpath ? `/${batch.source_subpath}` : ''}</code></>}
              {batch.note && ` · ${batch.note}`}</small>
          </div>
          <BatchStatus batch={batch} />
          <span className="muted tabular-nums">{importFinished(batch.status)
            ? `新建 ${formatNumber(batch.items_imported)} · 补全 ${formatNumber(batch.items_merged)} · 跳过 ${formatNumber(batch.items_skipped)} · 失败 ${formatNumber(batch.items_failed)}`
            : `${formatNumber(batch.items_total)} 个候选 · 已选 ${formatNumber(batch.items_selected)}`}</span>
          <Time value={batch.finished_at ?? batch.created_at} mode="short" />
        </li>)}
      </ul> : <p className="muted">{page > 1 ? '该页暂无批次记录。' : '暂无本地导入记录。'}</p>)}
      {history.data && (last > 1 || page > 1) && <nav className="pagination" aria-label="历史批次分页">
        <span>共 {formatNumber(history.data.total)} 条</span>
        <div className="row">
          <button className="button small" type="button" disabled={page <= 1} onClick={() => setPage(Math.min(page - 1, last))}>上一页</button>
          <button className="button small" type="button" disabled={page >= last} onClick={() => setPage(page + 1)}>下一页</button>
        </div>
      </nav>}
    </div>
  </Disclosure>
}

export function ImportSafetyNote() {
  return <small className="subtle">仅补全缺失内容，不覆盖已有归档</small>
}

export function useImportProgress(batch: ImportBatchView) {
  const [progress, setProgress] = useState<ImportProgressEvent>()
  const { id, status } = batch
  useEffect(() => {
    if (status !== 'scanning' && status !== 'queued' && status !== 'running') return
    return onStream('import.progress', (event) => {
      if (event.batch_id === id) setProgress(event)
    })
  }, [id, status])
  if (progress?.id !== id || (progress.status !== status && status !== 'queued')) return batch
  if (progress.status === 'scanning' && progress.scanned_files >= batch.scanned_files) return { ...batch, ...progress }
  if (progress.status === 'running' && (progress.items_processed > batch.items_processed
    || (progress.items_processed === batch.items_processed && progress.bytes_copied >= batch.bytes_copied))) {
    return { ...batch, ...progress }
  }
  return batch
}

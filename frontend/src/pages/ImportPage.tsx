import { FolderUp, HardDrive } from 'lucide-react'
import { useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { getImportBatch, getImportConfig } from '../api/endpoints'
import type { ImportBatchView } from '../api/types'
import { hasImportResults, ImportHistoryPanel, ImportSteps } from '../components/imports/ImportBatchPanels'
import { ImportDirectory } from '../components/imports/ImportDirectory'
import { ImportExecution, ImportScanning, StagedUpload } from '../components/imports/ImportExecution'
import { ImportPreview } from '../components/imports/ImportPreview'
import { ImportUpload } from '../components/imports/ImportUpload'
import { useVault } from '../components/Layout/VaultProvider'
import { Bytes, EmptyState, ErrorNotice } from '../components/ui'
import { useResource } from '../hooks/useResource'
import { invalidate, onStream } from '../stores/updates'
import { errorText, importWorking } from '../utils/labels'
import { positiveId } from '../utils/safety'

type SourceMode = 'upload' | 'scan'

export function ImportPage() {
  const [params, setParams] = useSearchParams()
  const mode = params.get('mode') === 'scan' ? 'scan' : 'upload'
  const batchParam = params.get('batch')
  const batchId = positiveId(batchParam)
  const config = useResource('import-config', getImportConfig, 'import-config')
  const selected = useResource(batchId ? String(batchId) : null, (signal) => getImportBatch(batchId!, signal), `import:${batchId}`)
  const { stats, notify, importUploading: uploading } = useVault()
  const { mutate, reload } = selected
  const batch = selected.data
  const batchMode = batch?.mode === 'directory' ? 'scan' : batch ? 'upload' : mode
  const active = Boolean(batch && importWorking(batch.status))
  const executionReached = batch && (batch.status === 'queued' || batch.status === 'running' || hasImportResults(batch))
  const previewReached = batch && (batch.status === 'preview_ready' || batch.items_total > 0 || batch.preview_truncated
    || (batch.status === 'expired' && batch.started_at !== null))
  const step = executionReached ? 2 : previewReached ? 1 : 0
  useEffect(() => onStream('import.updated', (view) => {
    if (view.id === batchId) mutate((current) => current.updated_at > view.updated_at ? current : view)
  }), [batchId, mutate])
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => { if (!document.hidden) reload() }, 5000)
    return () => clearInterval(timer)
  }, [active, reload])

  function source(nextMode: SourceMode) {
    void setParams({ mode: nextMode })
  }

  function onBatch(view: ImportBatchView) {
    if (batchId !== view.id) {
      void setParams({ mode: view.mode === 'directory' ? 'scan' : 'upload', batch: String(view.id) })
    } else {
      mutate((current) => current.updated_at > view.updated_at ? current : view)
    }
    invalidate('imports', `import:${view.id}`)
  }

  function onNew() {
    source(batchMode)
    invalidate('imports')
  }

  return <section className="page import-page">
    <header className="page-heading">
      <div className="stack tight">
        <h1>本地导入</h1>
        <p className="muted">从本机文件或服务器目录识别作品，审阅后保存到档案库。</p>
      </div>
      <div className="row wrap">
        <span className="pill tone-neutral"><HardDrive size={15} /><code>/library</code> 剩余 <Bytes value={stats.data?.library_free_bytes} /></span>
        <button className={`pill tone-${config.data?.directory_scan_enabled ? 'ok' : 'neutral'}`} type="button" disabled={uploading}
          onClick={() => source('scan')}>
          <FolderUp size={15} />{config.data ? (config.data.directory_scan_enabled ? '/import 已就绪' : '/import 未挂载') : '/import 状态'}
        </button>
      </div>
    </header>
    <ImportSteps step={step} />
    {batchParam === null && <div className="segmented import-source-tabs" role="group" aria-label="导入来源">
      <button type="button" className={mode === 'upload' ? 'selected' : ''} aria-pressed={mode === 'upload'} disabled={uploading}
        onClick={() => source('upload')}>上传文件 / 文件夹</button>
      <button type="button" className={mode === 'scan' ? 'selected' : ''} aria-pressed={mode === 'scan'} disabled={uploading}
        onClick={() => source('scan')}>扫描服务器目录</button>
    </div>}
    {batchParam === null && <ErrorNotice error={config.error} retry={config.reload} />}
    {batchParam === null && config.loading && <p className="muted" role="status">正在读取导入配置…</p>}
    {batchParam === null && config.data && (mode === 'upload'
      ? <ImportUpload config={config.data} onBatch={onBatch}
        onStagedError={(error) => notify(error instanceof ApiError
          ? errorText(error.code, error.message) : '批次仍在暂存，请从批次页继续操作。', 'warn')} />
      : <ImportDirectory config={config.data} reloadConfig={config.reload} onBatch={onBatch} useUpload={() => source('upload')} />)}
    {batchParam !== null && !batchId && <EmptyState title="批次编号无效"
      action={<button type="button" className="button" onClick={onNew}>返回来源选择</button>} />}
    {selected.loading && <p className="muted" role="status">正在读取批次…</p>}
    <ErrorNotice error={selected.error} retry={reload}>
      {!batch && batchId && <button type="button" className="button small" onClick={onNew}>返回来源选择</button>}
    </ErrorNotice>
    {batch && (batch.status === 'uploading' ? <StagedUpload key={batch.id} batch={batch} onBatch={onBatch} />
      : batch.status === 'scanning' ? <ImportScanning key={batch.id} batch={batch} onBatch={onBatch} />
        : batch.status === 'preview_ready' ? <ImportPreview key={batch.id} batch={batch} onBatch={onBatch} />
          : <ImportExecution key={batch.id} batch={batch} onBatch={onBatch} onNew={onNew} backgroundPath={`/import?mode=${batchMode}`} />)}
    <ImportHistoryPanel key={uploading || active || batch?.status === 'preview_ready' ? 'collapsed' : 'expanded'}
      batchId={batchId} disabled={uploading} collapsed={uploading || active || batch?.status === 'preview_ready'} />
  </section>
}

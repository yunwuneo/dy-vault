import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { getImportBatch, getImportConfig } from '../api/endpoints'
import type { ImportBatchView, ImportCreatorOptions, ImportCreatorStrategy } from '../api/types'
import { hasImportResults, ImportHistoryPanel, ImportSteps } from '../components/imports/ImportBatchPanels'
import { ImportDirectory } from '../components/imports/ImportDirectory'
import { ImportExecution, ImportScanning, StagedUpload } from '../components/imports/ImportExecution'
import { ImportPreview } from '../components/imports/ImportPreview'
import { ImportTargetConfig } from '../components/imports/ImportTargetConfig'
import { ImportUpload } from '../components/imports/ImportUpload'
import { useVault } from '../components/Layout/VaultProvider'
import { StoragePath } from '../components/StoragePath'
import { Bytes, EmptyState, ErrorNotice, Pill } from '../components/ui'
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
  const { stats, storage, writePause, notify, nonArchivedAccounts, importUploading: uploading } = useVault()
  const archive = storage.data
  const [defaultName, setDefaultName] = useState('')
  const selectedAccountId = positiveId(params.get('account_id'))
  const account = nonArchivedAccounts.find(({ id }) => id === selectedAccountId) ?? (selectedAccountId === undefined && nonArchivedAccounts.length === 1 ? nonArchivedAccounts[0] : undefined)
  const strategy = params.get('classify') === 'single' || params.get('classify') === 'single_creator' || (!params.has('classify') && params.has('creator_id')) ? 'single_creator' : 'auto_dir'
  const target: ImportCreatorOptions = params.get('target') === 'creator' ? {
    target_mode: 'creator', target_account_id: account?.id, creator_strategy: strategy,
    ...(strategy === 'single_creator' && { default_creator_id: positiveId(params.get('creator_id')), default_creator_name: defaultName || undefined }),
  } : { target_mode: 'library' }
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

  function targetParams(changes: Record<string, string | undefined>) {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value === undefined) next.delete(key)
      else next.set(key, value)
    }
    void setParams(next)
  }

  function source(nextMode: SourceMode) {
    targetParams({ mode: nextMode, batch: undefined })
  }

  function onBatch(view: ImportBatchView) {
    if (batchId !== view.id) {
      targetParams({ mode: view.mode === 'directory' ? 'scan' : 'upload', batch: String(view.id) })
    } else {
      mutate((current) => current.updated_at > view.updated_at ? current : view)
    }
    invalidate('imports', `import:${view.id}`)
  }

  function onNew() {
    source(batchMode)
    invalidate('imports')
  }
  function changeStrategy(value: ImportCreatorStrategy) {
    targetParams({ classify: value === 'single_creator' ? 'single' : 'subdir', ...(value === 'auto_dir' && { creator_id: undefined }) })
  }

  return <section className="page import-page">
    <header className="page-heading">
      <div className="stack tight">
        <h1>本地导入</h1>
        <p className="muted">上传文件或扫描挂载目录导入作品</p>
      </div>
      {writePause ? <Pill tone={writePause.tone}>{writePause.title}</Pill>
        : (archive || stats.data) && <span className="heading-meta row wrap tabular-nums">
          {archive ? <StoragePath path={archive.configured_path} compact /> : '媒体库'}
          <span>剩余 <Bytes value={archive ? archive.library_disk.free_bytes : stats.data?.library_free_bytes} /></span>
        </span>}
    </header>
    {writePause && <p className={`notice tone-${writePause.tone}`} role="status">
      {writePause.message}导入。{writePause.reason === 'migration' ? '迁移完成后可继续。' : '存储恢复后可继续。'}
    </p>}
    <ImportSteps step={step} />
    {batchParam === null && <ImportTargetConfig target={target} disabled={uploading}
      onTarget={(creator) => targetParams({ target: creator ? 'creator' : undefined })}
      onAccount={(id) => { setDefaultName(''); targetParams({ account_id: id ? String(id) : undefined, creator_id: undefined }) }}
      onStrategy={changeStrategy}
      onDefault={({ id, name }) => { setDefaultName(name ?? ''); if (id || params.has('creator_id')) targetParams({ creator_id: id ? String(id) : undefined }) }} />}
    {batchParam === null && <div className="segmented import-source-tabs" role="group" aria-label="导入来源">
      <button type="button" className={mode === 'upload' ? 'selected' : ''} aria-pressed={mode === 'upload'} disabled={uploading}
        onClick={() => source('upload')}>上传文件 / 文件夹</button>
      <button type="button" className={mode === 'scan' ? 'selected' : ''} aria-pressed={mode === 'scan'} disabled={uploading}
        title={config.data ? (config.data.directory_scan_enabled ? '/import 已就绪' : '/import 未挂载') : undefined}
        onClick={() => source('scan')}>扫描服务器目录
        {config.data && <><i className={`status-dot tone-${config.data.directory_scan_enabled ? 'ok' : 'warn'}`} aria-hidden="true" />
          <span className="sr-only">{config.data.directory_scan_enabled ? '，已就绪' : '，未挂载'}</span></>}
      </button>
    </div>}
    {batchParam === null && <ErrorNotice error={config.error} retry={config.reload} />}
    {batchParam === null && config.loading && <p className="muted" role="status">正在读取导入配置…</p>}
    {batchParam === null && config.data && (mode === 'upload'
      ? <ImportUpload config={config.data} target={target} onBatch={onBatch} onSingle={() => changeStrategy('single_creator')}
        onStagedError={(error) => notify(error instanceof ApiError
          ? errorText(error.code, error.message) : '批次仍在暂存，请从批次页继续操作。', 'warn')} />
      : <ImportDirectory config={config.data} target={target} reloadConfig={config.reload} onBatch={onBatch}
        useUpload={() => source('upload')} onSingle={() => changeStrategy('single_creator')} />)}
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

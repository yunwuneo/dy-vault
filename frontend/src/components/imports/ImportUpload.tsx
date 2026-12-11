import { FilePlus, FolderOpen, Upload, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { cancelImportBatch, createUploadBatch, triggerUploadScan, uploadBatchFiles } from '../../api/endpoints'
import type { ImportBatchView, ImportConfig, ImportCreatorOptions } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { formatBytes, formatNumber, formatRate } from '../../utils/format'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, ErrorNotice, Pill, ProgressBar } from '../ui'
import { droppedFiles, ignoredUploadFile, uploadChunks, uploadFile, uploadForm, uploadIssue } from './uploadFiles'
import type { UploadFile } from './uploadFiles'

import { ImportCreatorForecast } from './ImportCreatorForecast'
import { importTargetIssue } from './ImportTargetConfig'

const folderInput = { webkitdirectory: '' }

export function ImportUpload({ config, target, onBatch, onStagedError, onSingle }: {
  config: ImportConfig; target: ImportCreatorOptions; onBatch: (batch: ImportBatchView) => void;
  onStagedError: (error: unknown) => void; onSingle: () => void
}) {
  const { notify, setImportUploading, writePause } = useVault()
  const [files, setFiles] = useState<UploadFile[]>([])
  const [ignored, setIgnored] = useState(0)
  const [duplicates, setDuplicates] = useState(0)
  const [note, setNote] = useState('')
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)
  const filePicker = useRef<HTMLInputElement>(null)
  const folderPicker = useRef<HTMLInputElement>(null)
  const controller = useRef<AbortController>(null)
  const [progress, setProgress] = useState({ bytes: 0, files: 0, rate: 0 })
  const [startingScan, setStartingScan] = useState(false)
  const [canceling, setCanceling] = useState(false)
  const upload = useAction()
  const read = useAction()
  const fileRows = files.map((entry) => ({ entry, issue: uploadIssue(entry, config) }))
  const candidates = fileRows.filter(({ issue }) => issue === null).map(({ entry }) => entry)
  const oversized = fileRows.filter(({ issue }) => issue === '超出单文件上限').length
  const invalidPaths = fileRows.filter(({ issue }) => issue === '路径不受支持').length
  const total = candidates.reduce((sum, entry) => sum + entry.file.size, 0)
  const exceedsBatch = total > config.max_upload_batch_mb * 1024 ** 2 || candidates.length > config.max_upload_files
  const quota = `单文件 ≤ ${formatBytes(config.max_upload_file_mb * 1024 ** 2)} · 单批 ≤ ${formatNumber(config.max_upload_files)} 个 / ${formatBytes(config.max_upload_batch_mb * 1024 ** 2)}`
  const ratio = total ? progress.bytes / total : 0
  const disabled = upload.pending || read.pending
  const targetIssue = importTargetIssue(target)
  const issueId = useId()
  const cannotUpload = !!writePause || Boolean(targetIssue) || disabled || !candidates.length || oversized > 0 || invalidPaths > 0 || exceedsBatch
  const submitIssue = writePause?.message ?? targetIssue ?? (!files.length ? '请先选择要上传的文件。'
    : !candidates.length && !oversized && !invalidPaths ? '所选文件中没有可上传的文件。' : undefined)

  useEffect(() => () => {
    const operation = controller.current
    if (!operation) return
    controller.current = null
    setImportUploading(false)
    if (!operation.signal.aborted) {
      operation.abort('unmount')
      notify('上传已因离开页面而中断', 'warn')
    }
  }, [notify, setImportUploading])
  useEffect(() => {
    if (!upload.pending) return
    function preventUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', preventUnload)
    return () => window.removeEventListener('beforeunload', preventUnload)
  }, [upload.pending])

  function removeIssue(issue: NonNullable<ReturnType<typeof uploadIssue>>) {
    setFiles(fileRows.filter((row) => row.issue !== issue).map(({ entry }) => entry))
  }

  function add(entries: UploadFile[]) {
    const reserved = new Set(files.map(({ path }) => path))
    const accepted: UploadFile[] = []
    let skipped = 0
    let repeated = 0
    for (const entry of entries) {
      if (ignoredUploadFile(entry.path)) skipped++
      else if (reserved.has(entry.path)) repeated++
      else {
        reserved.add(entry.path)
        accepted.push(entry)
      }
    }
    setFiles((current) => [...current, ...accepted])
    setIgnored((current) => current + skipped)
    setDuplicates((current) => current + repeated)
  }

  function start() {
    if (cannotUpload) return
    void upload.run(async () => {
      const operation = new AbortController()
      controller.current = operation
      setImportUploading(true)
      setProgress({ bytes: 0, files: 0, rate: 0 })
      let batch: ImportBatchView | undefined
      let scanning = false
      const started = performance.now()
      const rate = (bytes: number) => bytes / Math.max(0.25, (performance.now() - started) / 1000)
      try {
        batch = await createUploadBatch({ ...target, note: note.trim() || null })
        let bytes = 0
        let completed = 0
        for (const chunk of uploadChunks(candidates, config.max_upload_chunk_files)) {
          operation.signal.throwIfAborted()
          const result = await uploadBatchFiles(batch.id, uploadForm(chunk.files), {
            signal: operation.signal,
            onProgress: (event) => {
              if (!event.lengthComputable) return
              const sent = bytes + Math.round(chunk.bytes * (event.loaded / event.total))
              setProgress({ bytes: sent, files: completed, rate: rate(sent) })
            },
          })
          bytes = result.uploaded_bytes
          completed = result.uploaded_files
          setProgress({ bytes, files: completed, rate: rate(bytes) })
        }
        operation.signal.throwIfAborted()
        scanning = true
        setStartingScan(true)
        const scanned = await triggerUploadScan(batch.id, target)
        if (!operation.signal.aborted) onBatch(scanned)
      } catch (error) {
        let cleanupFailed = false
        if (batch && !scanning) {
          try { await cancelImportBatch(batch.id) } catch (cancelError) {
            cleanupFailed = true
            if (controller.current === operation) {
              onStagedError(cancelError)
              onBatch(batch)
            }
          }
        }
        if (controller.current === operation) {
          if (operation.signal.reason === 'user' && !cleanupFailed) notify('上传已取消', 'neutral')
          if (!operation.signal.aborted) {
            if (batch && scanning) {
              onStagedError(error)
              onBatch(batch)
            }
            throw error
          }
        }
      } finally {
        if (controller.current === operation) {
          controller.current = null
          setImportUploading(false)
          setStartingScan(false)
          setCanceling(false)
        }
        invalidate('imports')
      }
    })
  }

  const acceptPicked = (input: HTMLInputElement) => {
    add(Array.from(input.files ?? [], (file) => uploadFile(file)))
    input.value = ''
  }
  return <section className="panel stack import-source-panel" aria-label="上传文件或文件夹">
    <div className={`import-drop-zone ${dragging ? 'dragging' : ''}`} aria-busy={read.pending}
      onDragEnter={(event) => { event.preventDefault(); if (!disabled) { dragDepth.current++; setDragging(true) } }}
      onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = disabled ? 'none' : 'copy' }}
      onDragLeave={() => { if (--dragDepth.current <= 0) { dragDepth.current = 0; setDragging(false) } }}
      onDrop={(event) => {
        event.preventDefault()
        dragDepth.current = 0
        setDragging(false)
        if (!disabled) {
          const transfer = event.dataTransfer
          void read.run(async () => { add(await droppedFiles(transfer)) })
        }
      }}>
      <span className="empty-icon"><Upload size={23} /></span>
      <strong>{read.pending ? '正在读取文件夹…' : '拖放文件或多级文件夹到这里'}</strong>
      <p className="muted">可混合选择视频、图片、音频和 JSON、NFO、TXT 元数据。</p>
      <div className="row wrap">
        <button type="button" className="button" disabled={disabled} onClick={() => filePicker.current?.click()}><FilePlus size={16} />选择文件</button>
        <button type="button" className="button" disabled={disabled} onClick={() => folderPicker.current?.click()}><FolderOpen size={16} />选择文件夹</button>
      </div>
      <input hidden ref={filePicker} type="file" multiple onChange={(event) => acceptPicked(event.currentTarget)} />
      <input hidden ref={folderPicker} type="file" multiple {...folderInput} onChange={(event) => acceptPicked(event.currentTarget)} />
    </div>
    {target.target_mode === 'creator' && target.creator_strategy === 'auto_dir' &&
      <ImportCreatorForecast files={candidates} onSingle={onSingle} disabled={disabled} />}
    {!exceedsBatch && oversized === 0 && <small className="heading-meta">{quota}</small>}
    <ErrorNotice error={read.error}><span>可用「选择文件夹」重新选择无法读取的目录。</span></ErrorNotice>
    {(files.length > 0 || ignored > 0 || duplicates > 0) && <section className="stack tight" aria-label="已选择文件">
      <div className="spread wrap"><strong>已选择 {formatNumber(files.length)} 个文件</strong>
        <div className="row wrap">
          {files.length > 0 && <button type="button" className="button small" disabled={disabled} onClick={() => filePicker.current?.click()}>继续添加</button>}
          {oversized > 0 && <button type="button" className="button small" disabled={disabled} onClick={() => removeIssue('超出单文件上限')}>移除超限项</button>}
          {invalidPaths > 0 && <button type="button" className="button small" disabled={disabled} onClick={() => removeIssue('路径不受支持')}>移除异常路径</button>}
          <button type="button" className="button small" disabled={disabled} onClick={() => { setFiles([]); setIgnored(0); setDuplicates(0) }}>清空</button>
        </div>
      </div>
      {(oversized > 0 || invalidPaths > 0 || exceedsBatch) && <div className="notice tone-warn" role="alert">
        <div>{[
          oversized > 0 && `超出单文件上限 ${formatNumber(oversized)} 个`,
          invalidPaths > 0 && `路径不受支持 ${formatNumber(invalidPaths)} 个`,
          exceedsBatch && '超出批次上限',
        ].filter(Boolean).join(' · ')}。请移除相应文件后上传。
          {(exceedsBatch || oversized > 0) && <div><small>{quota}</small></div>}
        </div>
      </div>}
      {(ignored > 0 || duplicates > 0) && <small className="muted">
        {[ignored > 0 && `已忽略 ${formatNumber(ignored)} 个系统文件`, duplicates > 0 && `已跳过 ${formatNumber(duplicates)} 个重复路径`].filter(Boolean).join(' · ')}
      </small>}
      {!!files.length && <ul className="import-file-list">
        {fileRows.map(({ entry, issue }) => <li key={entry.path} className="row">
          <span className="mono grow break-text">{entry.path}</span>
          <span className="nowrap"><Bytes value={entry.file.size} /></span>
          {issue === '超出单文件上限' || issue === '路径不受支持' ? <Pill tone="warn">{issue}</Pill>
            : <small className="subtle nowrap">{issue ?? (/\.([^.]+)$/.exec(entry.file.name)?.[1]?.toUpperCase() || '文件')}</small>}
          <button type="button" className="button flat small icon-button" disabled={disabled} aria-label={`移除 ${entry.path}`}
            onClick={() => setFiles(files.filter(({ path }) => path !== entry.path))}><X size={15} /></button>
        </li>)}
      </ul>}
    </section>}
    <form className="stack" onSubmit={(event) => { event.preventDefault(); start() }}>
      {files.length > 0 && <label className="field">批次备注（可选）
        <input type="text" maxLength={1024} value={note} readOnly={upload.pending} onChange={(event) => setNote(event.target.value)} />
      </label>}
      {!upload.pending && <div className="actions">
        {submitIssue && <small id={issueId} className="text-warn">{submitIssue}</small>}
        <button className="button primary" type="submit" disabled={cannotUpload} aria-describedby={submitIssue ? issueId : undefined}>
          <Upload size={16} />{target.target_mode === 'creator' ? '上传并识别博主' : '上传并识别'} ({formatNumber(candidates.length)})</button>
      </div>}
    </form>
    <ErrorNotice error={upload.error} />
    {upload.pending && <div className="stack tight">
      <div className="spread wrap">
        <strong>{canceling ? '正在取消上传…' : startingScan ? '正在启动识别…' : '正在上传文件'}</strong>
        <span className="mono">{Math.min(100, Math.floor(ratio * 100))}%</span>
      </div>
      <ProgressBar label="上传进度" value={ratio} />
      <div className="spread wrap">
        <p className="muted mono"><Bytes value={progress.bytes} /> / <Bytes value={total} /> · 已接收 {formatNumber(progress.files)} / {formatNumber(candidates.length)} 个 · {formatRate(progress.rate)}</p>
        <button type="button" className="button small" disabled={startingScan || canceling} onClick={() => {
          setCanceling(true)
          controller.current?.abort('user')
        }}>取消上传</button>
      </div>
    </div>}
  </section>
}

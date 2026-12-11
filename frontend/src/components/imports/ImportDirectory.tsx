import { ChevronRight, FolderOpen, FolderSearch } from 'lucide-react'
import { useId, useState } from 'react'
import { listImportDirectories, startDirectoryScan } from '../../api/endpoints'
import type { ImportBatchView, ImportConfig, ImportCreatorOptions } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useDebounce } from '../../hooks/useDebounce'
import { useResource } from '../../hooks/useResource'
import { formatNumber } from '../../utils/format'
import { Disclosure } from '../Disclosure'
import { useVault } from '../Layout/VaultProvider'
import { CopyButton, EmptyState, ErrorNotice } from '../ui'
import { importTargetIssue } from './ImportTargetConfig'
import { ImportDirectoryCreatorForecast } from './ImportCreatorForecast'

const readOnlyMount = `services:
  dy-vault:
    volumes:
      - ./import:/import:ro`

export function ImportDirectory({ config, target, reloadConfig, useUpload, onBatch, onSingle }: {
  config: ImportConfig; target: ImportCreatorOptions; reloadConfig: () => void; useUpload: () => void; onBatch: (batch: ImportBatchView) => void
  onSingle: () => void
}) {
  const { writePause } = useVault()
  const [subpath, setSubpath] = useState('')
  const [browsing, setBrowsing] = useState('')
  const [recursive, setRecursive] = useState(true)
  const [note, setNote] = useState('')
  const browse = useResource(config.directory_scan_enabled ? browsing : null, (signal) => listImportDirectories(browsing, signal))
  const forecastPath = useDebounce(subpath.trim(), 250)
  const creatorMode = target.target_mode === 'creator'
  const autoClassify = creatorMode && target.creator_strategy === 'auto_dir'
  const forecast = useResource(config.directory_scan_enabled && autoClassify && forecastPath !== browsing ? forecastPath : null,
    (signal) => listImportDirectories(forecastPath, signal))
  const listing = forecastPath === browsing ? browse.data : forecast.data
  const scan = useAction()
  const issueId = useId()
  const targetIssue = importTargetIssue(target)
  function enter(path: string) {
    setSubpath(path)
    if (browsing === path) browse.reload()
    else setBrowsing(path)
  }
  function retry() {
    reloadConfig()
    browse.reload()
  }
  if (!config.directory_scan_enabled) return <section className="panel stack import-source-panel">
    <EmptyState title="服务器导入目录未挂载或未启用"
      action={<div className="row wrap"><button type="button" className="button" onClick={retry}>重新检测</button>
        <button type="button" className="button primary" onClick={useUpload}>改用上传文件</button></div>}>
      将来源目录以只读方式挂载到容器后，再检测挂载状态。
    </EmptyState>
    <Disclosure variant="subtle" title="Docker 只读挂载配置指引" lazy>
      <div className="stack tight">
        <div className="spread wrap"><code>docker-compose.yml</code><CopyButton value={readOnlyMount} label="复制挂载配置" /></div>
        <pre className="import-compose mono"><code>{readOnlyMount}</code></pre>
      </div>
    </Disclosure>
  </section>
  const root = config.scan_root_display ?? '/import'
  const segments = (browse.data?.subpath ?? '').split('/').filter(Boolean)
  return <section className="panel stack import-source-panel" aria-label="扫描服务器目录">
    <p className="subtle">只读扫描 {root}，确认后复制到归档库。</p>
    <form className="stack" onSubmit={(event) => {
      event.preventDefault()
      if (targetIssue || writePause) return
      void scan.run(async () => onBatch(await startDirectoryScan({ ...target, subpath: subpath.trim(), recursive, note: note.trim() || null })))
    }}>
      <label className="field">相对子路径
        <span className="row import-path-input"><code>{root}/</code>
          <input type="text" maxLength={1024} value={subpath} placeholder="留空扫描导入根目录"
            onChange={(event) => setSubpath(event.target.value)} />
        </span>
      </label>
      <div className="import-browser">
        <nav className="row wrap import-breadcrumbs" aria-label="服务器目录">
          <button className="text-button mono" type="button" onClick={() => enter('')}>{root}</button>
          {segments.map((segment, index) => <span className="row" key={index}><ChevronRight size={14} />
            <button className="text-button mono break-text" type="button" onClick={() => enter(segments.slice(0, index + 1).join('/'))}>{segment}</button>
          </span>)}
          <button className="button small import-browse-button" type="button" onClick={() => enter(subpath.trim())}>浏览输入路径</button>
        </nav>
        {browse.loading && <p className="muted import-browser-message" role="status">正在读取目录…</p>}
        <ErrorNotice error={browse.error} retry={retry}><button className="button small" type="button" onClick={useUpload}>改用上传文件</button></ErrorNotice>
        {browse.data && (browse.data.entries.length ? <ul className="import-directory-list">
          {browse.data.entries.map((entry) => <li key={entry.subpath} className="row">
            <button type="button" className={`button flat grow ${subpath === entry.subpath ? 'selected' : ''}`}
              aria-pressed={subpath === entry.subpath} onClick={() => setSubpath(entry.subpath)}>
              <FolderOpen size={16} /><span className="break-text">{entry.name}</span>
              <small className="muted tabular-nums">{formatNumber(entry.direct_file_count)} 文件 · {formatNumber(entry.direct_subdir_count)} 子目录</small>
            </button>
            <button type="button" className="button small" onClick={() => enter(entry.subpath)} aria-label={`进入 ${entry.name}`}>进入<ChevronRight size={14} /></button>
          </li>)}
        </ul> : <p className="muted import-browser-message">此目录没有可浏览的子目录。</p>)}
      </div>
      {autoClassify && forecastPath === subpath.trim() && listing &&
        <ImportDirectoryCreatorForecast listing={listing} onSingle={onSingle} disabled={scan.pending} />}
      <label className="checkbox fit"><input type="checkbox" checked={recursive} onChange={(event) => setRecursive(event.target.checked)} />递归扫描子目录</label>
      <label className="field">批次备注（可选）
        <input type="text" maxLength={1024} value={note} onChange={(event) => setNote(event.target.value)} />
      </label>
      <ErrorNotice error={scan.error} />
      <div className="actions">
        {targetIssue && <small id={issueId} className="text-warn">{targetIssue}</small>}
        <button className="button primary" type="submit" disabled={scan.pending || Boolean(targetIssue) || !!writePause}
          title={writePause?.message} aria-describedby={targetIssue ? issueId : undefined}>
          <FolderSearch size={16} />{scan.pending ? '正在启动扫描…' : creatorMode ? '开始扫描并识别博主' : '开始扫描并识别'}</button>
      </div>
    </form>
  </section>
}

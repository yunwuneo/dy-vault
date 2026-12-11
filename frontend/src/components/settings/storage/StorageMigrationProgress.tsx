import { useEffect, useId, useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView } from '../../../api/types'
import { useAction } from '../../../hooks/useAction'
import {
  rememberStorageCancellation, setStorageCancellationPending, useStorageCancellationRequested, useStorageMigrationProgress,
} from '../../../stores/migrationProgressStore'
import { formatDuration, formatNumber, formatRate } from '../../../utils/format'
import { migrationStageLabels, migrationStatusLabels } from '../../../utils/labels'
import { coverageRatio, etaSeconds, migrationPercent } from '../../../utils/storage'
import { Bytes, Dialog, ErrorNotice, Pill, ProgressBar } from '../../ui'
import { MigrationStages } from './MigrationStages'
import { storageDialogAutofocus, StorageRoute } from './StorageControls'

export function StopStorageOperation({ migration, stopping, onChanged }: {
  migration: StorageMigrationDetailView; stopping: boolean; onChanged: (migration: StorageMigrationDetailView) => void
}) {
  const cleanup = migration.cleanup_status === 'running'
  const switching = migration.status === 'switching'
  const reasonId = useId()
  const [show, setShow] = useState(false)
  const action = useAction()
  const label = cleanup ? '停止清理' : '取消迁移'
  return <div className="actions wrap">
    {switching && <small className="muted" id={reasonId}>切换路径阶段无法取消（通常仅需数秒）</small>}
    <button type="button" className="button small" disabled={switching || stopping || action.pending}
      aria-describedby={switching ? reasonId : undefined} onClick={() => setShow(true)}>{stopping ? '正在停止…' : label}</button>
    {show && <Dialog title={label} onClose={() => setShow(false)} dismissible={!action.pending}>
      <div className="dialog-body stack">
        <p>{cleanup ? '媒体库已切换到新路径。停止后，剩余的旧文件可稍后手动清理。'
          : '服务会安全停止复制。已复制的文件会保留供下次迁移使用，媒体库继续使用原路径。'}</p>
        <ErrorNotice error={action.error} />
        {switching && <p className="notice tone-warn">正在切换路径，此阶段无法取消。</p>}
        <div className="actions">
          <button type="button" className="button" ref={storageDialogAutofocus} onClick={() => setShow(false)} disabled={action.pending}>{cleanup ? '继续清理' : '继续迁移'}</button>
          <button type="button" className="button danger" disabled={action.pending || switching || stopping}
            onClick={() => void action.run(async () => {
              setStorageCancellationPending(migration, true)
              try {
                const result = await api.cancelStorageMigration(migration.id)
                rememberStorageCancellation({ ...result, cancel_requested: result.cancel_requested ?? true })
                setShow(false)
                onChanged(result)
              } finally {
                setStorageCancellationPending(migration, false)
              }
            })}>{action.pending ? '正在提交…' : cleanup ? '确认停止' : '确认取消'}</button>
        </div>
      </div>
    </Dialog>}
  </div>
}

export function CleanupProgress({ migration }: { migration: StorageMigrationDetailView }) {
  const files = migration.files_copied + migration.files_skipped
  const processed = migration.cleanup_files_deleted + migration.cleanup_files_skipped + migration.cleanup_files_failed
  return <div className="stack tight storage-thin">
    <div className="spread wrap tabular-nums">
      <span>已处理 {formatNumber(processed)} / {formatNumber(files)} 个文件</span>
      <span>已释放 <Bytes value={migration.cleanup_bytes_freed} /></span>
    </div>
    <ProgressBar label="旧目录清理进度" value={processed > 0 ? coverageRatio(processed, files) : null} />
  </div>
}

export function StorageMigrationProgress({ migration, onChanged }: {
  migration: StorageMigrationDetailView; onChanged: (migration: StorageMigrationDetailView) => void
}) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  const live = useStorageMigrationProgress(migration.id)
  const stopping = useStorageCancellationRequested(migration)
  const switching = migration.status === 'switching'
  const migrate = migration.mode === 'migrate'
  const stage = switching ? 'switching' : live?.current_stage ?? migration.current_stage ?? 'preparing'
  const stageLabel = migrationStageLabels[stage] ?? '准备迁移'
  const steps = migrate ? ['预检', '复制与校验', '切换路径', migration.source_policy === 'delete_source' ? '清理旧文件' : '完成']
    : ['预检', '切换路径', '完成']
  const current = switching ? (migrate ? 2 : 1) : stage === 'copying' ? 1 : 0
  const percent = migrationPercent(migration, live)
  const copied = Math.max(migration.files_copied, live?.files_copied ?? 0)
  const skipped = Math.max(migration.files_skipped, live?.files_skipped ?? 0)
  const failed = Math.max(migration.files_failed, live?.files_failed ?? 0)
  const remaining = Math.max(0, Math.max(migration.files_total, live?.files_total ?? 0) - copied - skipped - failed)
  const total = Math.max(migration.bytes_total, live?.bytes_total ?? 0)
  const bytes = Math.max(migration.bytes_copied + migration.bytes_skipped, (live?.bytes_copied ?? 0) + (live?.bytes_skipped ?? 0))
  const works = Math.max(migration.works_processed, live?.works_processed ?? 0)
  const rate = stage === 'copying' && live?.bytesPerSec ? live.bytesPerSec : null
  const eta = etaSeconds(total - bytes, rate)
  const elapsed = now - Date.parse(migration.started_at)
  const stageMessage = stage === 'scanning' ? '正在盘点归档文件…' : switching ? '正在切换媒体库路径…' : '正在检查目标路径…'
  const counters = [
    { label: '已迁移', count: copied }, { label: '已跳过', count: skipped, title: '目标中已存在且校验一致' },
    { label: '失败', count: failed, danger: failed > 0 }, { label: '剩余', count: remaining },
  ]
  return <div className="storage-migration stack">
    <div className="panel-heading">
      <div className="row wrap"><h3>迁移任务 #{migration.id}</h3>
        <Pill tone={stopping ? 'warn' : 'progress'} dot className={stopping ? undefined : 'storage-pulsing'}>
          {stopping ? '正在停止' : migrationStatusLabels[migration.status]}
        </Pill>
      </div>
      <span className="muted mono">已用时 {formatDuration(elapsed) || '00:00'}</span>
    </div>
    <StorageRoute source={migration.source_path} target={migration.target_path} />
    <MigrationStages steps={steps} current={current} />
    <span className={stopping ? 'muted' : 'sr-only'} aria-live="polite">{stageLabel}
      {stopping && ' · 完成当前文件后停止'}
    </span>
    <span className="sr-only" aria-live="polite">
      {percent !== null && stage === 'copying' ? `已完成百分之 ${Math.floor(percent / 10) * 10}` : ''}
    </span>
    <div className="stack">
      <div className="stack tight">
        {stage === 'copying' ? <div className="spread wrap tabular-nums">
          <span><Bytes value={bytes} /> / <Bytes value={total} /></span>
          <small className="muted">{percent ?? '—'}% · {rate ? formatRate(rate) : '—'} · 剩约 {eta ? formatDuration(eta * 1000) : '—'}</small>
        </div> : <p className="muted">{stageMessage}</p>}
        <ProgressBar label="媒体库字节迁移进度" value={percent == null ? null : percent / 100} />
      </div>
      {migrate && <>
        <div className="stack tight storage-thin">
          <small className="muted tabular-nums">作品 {formatNumber(works)} / {formatNumber(migration.works_total)}</small>
          <ProgressBar label="作品迁移进度" value={coverageRatio(works, migration.works_total)} />
        </div>
        <dl className="import-result-counts storage-counts">
          {counters.map(({ label, count, title, danger }) => <div key={label} title={title}>
            <dt>{label}</dt><dd className={danger ? 'tabular-nums text-danger' : 'tabular-nums'}>{formatNumber(count)}</dd>
          </div>)}
        </dl>
      </>}
    </div>
    <p className="notice tone-progress">新的同步、下载与导入已暂停。迁移会在后台继续。源存储可访问时，已有视频可照常浏览和播放。</p>
    <StopStorageOperation migration={migration} stopping={stopping} onChanged={onChanged} />
  </div>
}

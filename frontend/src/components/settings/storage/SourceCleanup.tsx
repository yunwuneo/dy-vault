import { Archive } from 'lucide-react'
import { useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView } from '../../../api/types'
import { useAction } from '../../../hooks/useAction'
import { useStorageCancellationRequested } from '../../../stores/migrationProgressStore'
import { formatNumber } from '../../../utils/format'
import { cleanupStatusLabels, storageFailureCodeLabels } from '../../../utils/labels'
import { StoragePath } from '../../StoragePath'
import { Bytes, Dialog, ErrorNotice, Pill } from '../../ui'
import { storageDialogAutofocus } from './StorageControls'
import { CleanupProgress, StopStorageOperation } from './StorageMigrationProgress'
import { cleanupNeedsAttention } from './storageState'

const remainingBytes = (migration: StorageMigrationDetailView) =>
  Math.max(0, migration.bytes_copied + migration.bytes_skipped - migration.cleanup_bytes_freed)

export function SourceCleanupBar({ migration, blocked, onHide, onCleanup, onChanged }: {
  migration: StorageMigrationDetailView; blocked?: string; onHide: () => void; onCleanup: () => void
  onChanged: (migration: StorageMigrationDetailView) => void
}) {
  const running = migration.cleanup_status === 'running'
  const pending = migration.cleanup_status === 'pending'
  const stopping = useStorageCancellationRequested(migration)
  const incomplete = cleanupNeedsAttention(migration)
  const tone = stopping || incomplete ? 'warn' : running ? 'progress' : 'neutral'
  return <div role="status" className={`notice tone-${tone} storage-cleanup stack`}>
    <div className="row wrap"><Archive size={16} aria-hidden="true" />
      <strong>{incomplete ? '旧目录清理未完成' : running ? '正在清理旧目录' : '旧目录仍保留为备份'}</strong>
      {!pending && <Pill tone={tone}>{stopping ? '正在停止' : cleanupStatusLabels[migration.cleanup_status]}</Pill>}
    </div>
    <div className="row wrap muted"><StoragePath path={migration.source_path} copy />
      <span>迁移清单 {formatNumber(migration.files_copied + migration.files_skipped)} 个文件 · 旧副本最多约 <Bytes value={remainingBytes(migration)} /></span>
    </div>
    {running ? <>
      {stopping && <small className="muted">清理旧文件 · 完成当前文件后停止</small>}
      <CleanupProgress migration={migration} />
      <StopStorageOperation migration={migration} stopping={stopping} onChanged={onChanged} />
    </> : <div className="row wrap">
      <button type="button" className="button small" onClick={onHide}>保留备份，不再提示</button>
      <button type="button" className="button small" onClick={onCleanup} disabled={Boolean(blocked)} title={blocked}>
        {incomplete ? '重试清理…' : '清理旧目录文件…'}
      </button>
      {blocked && <small className="muted">{blocked}</small>}
    </div>}
  </div>
}

export function SourceCleanupDialog({ migration, blocked, onClose, onChanged }: {
  migration: StorageMigrationDetailView; blocked?: string; onClose: () => void
  onChanged: (migration: StorageMigrationDetailView) => void
}) {
  const action = useAction()
  const [confirmed, setConfirmed] = useState(false)
  const blockedReason = migration.cleanup_blocked_reason
  const reason = blocked ?? (migration.can_cleanup_source ? undefined
    : (blockedReason && storageFailureCodeLabels[blockedReason]) || '此迁移记录的源目录暂不可清理。')
  return <Dialog title="清理旧目录文件" onClose={onClose} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <dl className="facts storage-facts">
        <div><dt>旧目录</dt><dd><StoragePath path={migration.source_path} copy wrap /></dd></div>
        <div><dt>当前媒体库</dt><dd><StoragePath path={migration.target_path} copy wrap /></dd></div>
        <div><dt>迁移清单</dt><dd>{formatNumber(migration.files_copied + migration.files_skipped)} 个文件</dd></div>
        <div><dt>旧副本估算上限</dt><dd><Bytes value={remainingBytes(migration)} /></dd></div>
      </dl>
      <p className="notice tone-warn">只删除清单中与新路径副本校验一致的旧文件。此操作不可撤销。</p>
      <label className="checkbox"><input type="checkbox" checked={confirmed} disabled={action.pending}
        onChange={(event) => setConfirmed(event.target.checked)} />我已确认新路径可正常播放，不再需要旧目录备份</label>
      <ErrorNotice error={action.error} />
      {reason && <p className="muted">{reason}</p>}
      <div className="actions">
        <button type="button" className="button" ref={storageDialogAutofocus} onClick={onClose} disabled={action.pending}>保留备份</button>
        <button type="button" className="button danger" disabled={action.pending || !confirmed || Boolean(reason)}
          onClick={() => void action.run(async () => {
            onChanged(await api.cleanupStorageSource(migration.id, migration.source_path))
            onClose()
          })}>{action.pending ? '正在提交…' : '删除旧目录文件'}</button>
      </div>
    </div>
  </Dialog>
}

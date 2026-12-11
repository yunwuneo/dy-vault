import { AlertTriangle, CheckCircle2, PauseCircle, XCircle } from 'lucide-react'
import type { StorageMigrationDetailView } from '../../../api/types'
import { formatDuration, formatNumber } from '../../../utils/format'
import { cleanupStatusLabels, storageFailureCodeLabels } from '../../../utils/labels'
import { StoragePath } from '../../StoragePath'
import { Bytes } from '../../ui'
import { MigrationFailures } from './MigrationFailures'
import { cleanupNeedsAttention } from './storageState'

export function StorageMigrationResult({ migration, onDismiss, onRetry, onCleanup }: {
  migration: StorageMigrationDetailView; onDismiss: () => void; onRetry: () => void; onCleanup?: () => void
}) {
  const switched = migration.status === 'succeeded' && Boolean(migration.switched_at)
  const cleanupIssue = switched && cleanupNeedsAttention(migration)
  const consumed = migration.cleanup_status === 'succeeded'
  const failed = migration.status === 'failed'
  const canceled = migration.status === 'canceled'
  const elapsed = migration.finished_at ? formatDuration(Date.parse(migration.finished_at) - Date.parse(migration.started_at)) : ''
  const failure = migration.error_code ? storageFailureCodeLabels[migration.error_code] ?? migration.error_message : migration.error_message
  const tone = cleanupIssue ? 'warn' : switched ? 'ok' : failed ? 'danger' : 'warn'
  const title = cleanupIssue ? `媒体库已切换到新路径 · ${cleanupStatusLabels[migration.cleanup_status]}`
    : switched ? migration.mode === 'migrate' ? '迁移完成，媒体库已切换到新路径' : '媒体库已切换到新路径'
      : failed ? migration.mode === 'migrate' ? '迁移未完成' : '路径切换未完成'
        : canceled ? '迁移已取消' : '迁移已中断'
  const Icon = cleanupIssue ? AlertTriangle : switched ? CheckCircle2 : failed ? XCircle : PauseCircle

  return <div className={`notice result-summary tone-${tone} storage-result stack`}>
    <div className="row wrap"><Icon size={17} aria-hidden="true" /><h3>{title}</h3></div>
    <div className="row wrap">
      {switched ? '目标路径' : '媒体库仍在使用原路径'} <StoragePath path={switched ? migration.target_path : migration.source_path} copy />
    </div>
    <p className="tabular-nums">
      {switched && migration.mode === 'migrate' && <>
        {formatNumber(migration.works_copied + migration.works_skipped)} 个作品 · 已迁移 <Bytes value={migration.bytes_copied} /> ·
        {' '}{formatNumber(migration.files_copied)} 个文件
        {migration.files_skipped > 0 && ` · 跳过 ${formatNumber(migration.files_skipped)} 个`}
        {consumed ? <> · 已清理旧目录，释放 <Bytes value={migration.cleanup_bytes_freed} /></>
          : cleanupIssue ? ` · 保留 ${formatNumber(migration.cleanup_files_failed + migration.cleanup_files_skipped)} 个未通过清理的文件`
            : ' · 已保留源目录'}
      </>}
      {switched && migration.mode === 'switch_only' && '已更新媒体库配置，文件保留在原有目录。'}
      {!switched && <>
        {failure || (canceled ? '服务已安全停止复制。' : '已保留复制到目标目录的文件，可继续迁移。')}
        {migration.files_failed > 0 && ` · ${formatNumber(migration.files_failed)} 个文件处理失败`}
        {migration.bytes_total > 0 && <> · 已复制 <Bytes value={migration.bytes_copied} /> / <Bytes value={migration.bytes_total} /></>}
      </>}
      {elapsed && ` · 耗时 ${elapsed}`}
    </p>
    {cleanupIssue && migration.cleanup_error_message && <p className="muted break-text">{migration.cleanup_error_message}</p>}
    <MigrationFailures migration={migration} />
    <div className="row wrap">
      {!switched && <button type="button" className="button small primary" onClick={onRetry}>
        {migration.mode === 'switch_only' ? '重新检测路径' : failed ? '重试迁移' : '继续迁移'}
      </button>}
      {cleanupIssue && onCleanup && <button type="button" className="button small" onClick={onCleanup}>重试清理…</button>}
      <button type="button" className="button small" onClick={onDismiss}>知道了</button>
    </div>
  </div>
}

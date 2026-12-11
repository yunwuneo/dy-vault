import { useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView } from '../../../api/types'
import { useResource } from '../../../hooks/useResource'
import { formatNumber } from '../../../utils/format'
import { cleanupStatusLabels, migrationStatusLabels } from '../../../utils/labels'
import { Disclosure } from '../../Disclosure'
import { Bytes, ErrorNotice, Pagination, Pill, Time } from '../../ui'
import { MigrationFailures } from './MigrationFailures'
import { StorageRoute } from './StorageControls'
import { cleanupNeedsAttention } from './storageState'

export function MigrationHistory({ cleanupBlocked, onCleanup }: {
  cleanupBlocked?: string; onCleanup: (migration: StorageMigrationDetailView) => void
}) {
  const [open, setOpen] = useState(false)
  const [page, setPage] = useState(1)
  const pageSize = 10
  const history = useResource(String(page), (signal) => api.storageMigrations(page, pageSize, signal), 'storage-migrations')
  const count = history.data ? `${formatNumber(history.data.total)} 条` : undefined
  return <Disclosure title="迁移记录" meta={count} variant="subtle" open={open} onOpenChange={setOpen} lazy>
    <div className="stack">
      <ErrorNotice error={history.error} retry={history.reload} />
      {history.loading && <p className="muted" role="status">正在读取迁移记录…</p>}
      {history.data && (history.data.items.length ? <>
        <ul className="storage-history-list">
          {history.data.items.map((migration) => {
            const { status, cleanup_status: cleanup } = migration
            const tone = cleanupNeedsAttention(migration) ? 'warn' : status === 'succeeded' ? 'ok'
              : status === 'failed' ? 'danger' : status === 'running' || status === 'switching' ? 'progress' : 'warn'
            return <li key={migration.id} className="stack storage-history-row">
              <div className="panel-heading">
                <div className="row wrap"><strong>#{migration.id}</strong>
                  <Time value={migration.created_at} mode="short" />
                  <Pill>{migration.mode === 'migrate' ? '迁移' : '仅切换'}</Pill>
                  <Pill tone={cleanup === 'running' ? 'progress' : tone}>
                    {cleanup === 'running' || cleanupNeedsAttention(migration) ? cleanupStatusLabels[cleanup] : migrationStatusLabels[status]}
                  </Pill>
                  {migration.mode === 'migrate' && <Bytes value={migration.bytes_copied + migration.bytes_skipped} />}
                </div>
                {migration.can_cleanup_source && <button type="button" className="text-button" disabled={Boolean(cleanupBlocked)}
                  title={cleanupBlocked} onClick={() => onCleanup(migration)}>清理旧目录…</button>}
              </div>
              <StorageRoute source={migration.source_path} target={migration.target_path} compact />
              <MigrationFailures migration={migration} />
            </li>
          })}
        </ul>
        {history.data.total > pageSize && <Pagination page={page} pageSize={pageSize} total={history.data.total} onPage={setPage} />}
      </> : <p className="muted">暂无迁移记录。</p>)}
    </div>
  </Disclosure>
}

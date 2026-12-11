import { useState } from 'react'
import type { StorageFailureView, StorageMigrationDetailView } from '../../../api/types'
import { storageFailureCodeLabels } from '../../../utils/labels'
import { Disclosure } from '../../Disclosure'
import { CopyButton, Pagination, Pill } from '../../ui'

function FailureList({ items, truncated }: { items: StorageFailureView[]; truncated: boolean }) {
  const [page, setPage] = useState(1)
  const pageSize = 25
  const current = Math.min(page, Math.max(1, Math.ceil(items.length / pageSize)))
  const paths = [...new Set(items.map(({ rel }) => rel).filter(Boolean))].join('\n')
  return <div className="stack">
    {paths && <div className="row"><CopyButton value={paths} label="复制路径列表" /></div>}
    {truncated && <p className="notice tone-warn">服务端仅保留部分失败明细，此处显示已记录的条目。</p>}
    {items.length > 0 && <ul className="import-result-list">
      {items.slice((current - 1) * pageSize, current * pageSize).map(({ code, rel, message }, index) =>
        <li key={`${rel}-${code}-${index}`} className="storage-failure-row stack tight">
          <div className="row wrap"><code className="break-text">{rel || '任务'}</code><Pill tone="warn">{storageFailureCodeLabels[code] ?? code}</Pill></div>
          {message && <Disclosure title="详情" variant="inline" lazy><p className="break-text">{message}</p></Disclosure>}
        </li>)}
    </ul>}
    {items.length > pageSize && <Pagination page={current} pageSize={pageSize} total={items.length} onPage={setPage} />}
  </div>
}

export function MigrationFailures({ migration }: { migration: StorageMigrationDetailView }) {
  const cleanupTruncated = migration.cleanup_status !== 'running'
    && migration.cleanup_files_failed + migration.cleanup_files_skipped > migration.cleanup_failures.length
  const groups = [
    { title: '迁移失败明细', items: migration.failures, truncated: migration.failures_truncated },
    { title: '清理失败明细', items: migration.cleanup_failures, truncated: cleanupTruncated },
  ]
  return <>{groups.map(({ title, items, truncated }) => (items.length > 0 || truncated) && <Disclosure
    key={title} title={title} meta={`${items.length} 项`} variant="surface" lazy>
    <FailureList items={items} truncated={truncated} />
  </Disclosure>)}</>
}

import type { StorageDiskView } from '../../../api/types'
import { formatBytes } from '../../../utils/format'
import { Bytes } from '../../ui'

export function StorageVolumeMeter({ disk, label, archive, reserve, compact = false }: {
  disk: StorageDiskView; label: string; archive?: number; reserve?: number; compact?: boolean
}) {
  const { total_bytes: total, free_bytes: free, used_bytes: used } = disk
  if (total == null || total <= 0 || free == null || used == null) {
    return compact ? <small className="muted">容量信息不可用</small>
      : <div className="storage-capacity-empty muted">容量信息不可用</div>
  }
  const occupied = Math.min(total, Math.max(0, used))
  const archived = Math.max(0, Math.min(occupied, archive ?? 0))
  const reservePosition = reserve && reserve > 0 ? Math.min(99.8, Math.max(0, (total - reserve) / total * 100)) : undefined
  const size = (bytes: number) => ({ width: bytes / total * 100 + '%' })
  return <>
    <span className="storage-meter" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={total}
      aria-valuenow={occupied} aria-valuetext={`已用 ${formatBytes(used)}，共 ${formatBytes(total)}${archive === undefined ? '' : '，其中归档媒体 ' + formatBytes(archive)}`}>
      <span className="storage-meter-track">
        <span className="seg-vault" style={size(archived)} />
        <span className="seg-other" style={size(occupied - archived)} />
      </span>
      {reservePosition !== undefined && <span className="storage-meter-reserve" style={{ insetInlineStart: reservePosition + '%' }}
        title={`最低预留 ${formatBytes(reserve)}`} />}
    </span>
    <span className="storage-meter-legend">
      {archive !== undefined && <span><i className="seg-vault" />归档媒体 <Bytes value={archive} /></span>}
      {!compact && <span><i className="seg-other" />{archive === undefined ? '已用' : '其他占用'} <Bytes value={Math.max(0, used - (archive ?? 0))} /></span>}
      <span className="storage-free"><i className="seg-free" />可用 <Bytes value={free} /> / 共 <Bytes value={total} /></span>
      {reservePosition !== undefined && <span><i className="seg-reserve" />预留 <Bytes value={reserve} /></span>}
    </span>
  </>
}

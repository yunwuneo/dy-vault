import { ArrowRight, ChevronDown, Database, HardDrive } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { StorageStatusView } from '../../../api/types'
import { formatNumber } from '../../../utils/format'
import { storageHealthLabels } from '../../../utils/labels'
import { isExternalStorage } from '../../../utils/storage'
import { StoragePath } from '../../StoragePath'
import { Bytes, Pill, Time } from '../../ui'
import { StorageVolumeMeter } from './StorageVolumeMeter'

export function StorageOverview({ storage, reserve, active, formOpen, onTarget, onReset }: {
  storage: StorageStatusView; reserve?: number; active: boolean; formOpen: boolean; onTarget: () => void; onReset: () => void
}) {
  const external = isExternalStorage(storage)
  const healthTone = storage.health === 'online' ? 'ok' : storage.health === 'read_only' ? 'warn' : 'danger'
  const low = storage.library_disk.free_bytes != null && reserve != null && storage.library_disk.free_bytes < reserve
  return <>
    <div className="storage-overview">
      <article className={`storage-volume tone-${healthTone}`} data-state={storage.health} data-low={low || undefined}>
        <header className="storage-volume-head">
          <HardDrive size={16} strokeWidth={1.65} aria-hidden="true" />媒体库
          <Pill tone={external ? 'progress' : 'neutral'}>{external ? '外部存储' : '默认路径'}</Pill>
          <Pill tone={healthTone}>
            {storage.health === 'online' ? '可访问' : storageHealthLabels[storage.health]}
          </Pill>
        </header>
        <StoragePath path={storage.configured_path} external={external} copy />
        {storage.library.root && storage.library.root !== storage.configured_path && <div className="storage-volume-meta">
          实际位置 <StoragePath path={storage.library.root} copy />
        </div>}
        {(storage.mount_point || storage.fs_type || storage.is_network_fs) && <div className="row wrap storage-volume-meta">
          {storage.mount_point && <span className="row">挂载点 <StoragePath path={storage.mount_point} compact copy /></span>}
          {storage.fs_type && <span>{storage.fs_type}</span>}
          {storage.is_network_fs && <Pill tone="warn" title="网络文件系统可能影响播放和迁移速度">网络存储</Pill>}
        </div>}
        <StorageVolumeMeter disk={storage.library_disk} label="媒体库卷容量" archive={storage.media_total_bytes} reserve={reserve} />
        <p className="storage-volume-stats">作品记录 {formatNumber(storage.works_count)} · 已归档媒体 {formatNumber(storage.media_files_count)} 个 · 媒体总大小 <Bytes value={storage.media_total_bytes} />
          {storage.health !== 'online' && <> · 最近检测 <Time value={storage.checked_at} mode="relative" /></>}
        </p>
      </article>
      <article className="storage-volume">
        <header className="storage-volume-head">
          <Database size={16} strokeWidth={1.65} aria-hidden="true" />数据库与密钥 <Pill>本地固定</Pill>
        </header>
        <StoragePath path="/data" copy />
        {storage.data_fs_type && <small className="storage-volume-meta">{storage.data_fs_type}</small>}
        <StorageVolumeMeter disk={storage.data} label="数据卷容量" />
        <p className="storage-volume-meta">数据库、密钥与任务记录保留在本地 <code>/data</code>，媒体库迁移只搬运归档文件。</p>
        {storage.same_filesystem_as_data && <p className="storage-volume-meta">与媒体库位于同一文件系统</p>}
      </article>
    </div>
    <div className="panel-heading">
      {!active && <div className="row wrap">
        <button type="button" className="button" aria-expanded={formOpen} aria-controls={formOpen ? 'storage-target-form' : undefined} onClick={onTarget}>
          {formOpen ? '收起存储位置设置' : '更换存储位置'}<ChevronDown size={15} className="storage-target-chevron" aria-hidden="true" />
        </button>
        {external && <button type="button" className="text-button" onClick={onReset}>恢复默认路径…</button>}
      </div>}
      <Link className="text-button row wrap" to="#download-settings">预留阈值在「同步与下载」中调整 <ArrowRight size={14} aria-hidden="true" /></Link>
    </div>
  </>
}

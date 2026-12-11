import { HardDrive } from 'lucide-react'
import type { StorageMountView } from '../../../api/types'
import { Pill } from '../../ui'
import { StoragePath } from '../../StoragePath'
import { StorageVolumeMeter } from './StorageVolumeMeter'

export function MountCandidates({ mounts, selected, requiredBytes, onSelect }: {
  mounts: StorageMountView[]; selected?: string; requiredBytes?: number; onSelect: (mount: StorageMountView) => void
}) {
  return <div className="stack">
    <h4>检测到的挂载点</h4>
    {mounts.length === 0 ? <p className="notice tone-neutral">未检测到额外挂载点。可直接输入容器内路径，或先在 Docker 中挂载外部硬盘。</p>
      : <div className="storage-mount-grid" role="radiogroup" aria-label="检测到的挂载点">
        {mounts.map((mount) => {
          const disabled = mount.read_only || !mount.writable_hint
          const checked = selected === mount.path
          const low = mount.free_bytes != null && requiredBytes != null && mount.free_bytes < requiredBytes
          return <label key={mount.path} className="storage-mount">
            <input type="radio" name="storage-mount" className="sr-only" checked={checked} disabled={disabled}
              onChange={() => onSelect(mount)} />
            <span className="storage-volume-head">
              <HardDrive size={14} strokeWidth={1.65} aria-hidden="true" /><StoragePath path={mount.path} compact />
            </span>
            <span className="row wrap storage-volume-meta">
              {mount.fs_type}
              {mount.is_current && <Pill>当前所在</Pill>}
              {mount.read_only ? <Pill tone="warn">只读</Pill> : disabled && <Pill tone="warn">不可写</Pill>}
              {mount.is_network_fs && <Pill tone="warn">网络存储</Pill>}
              {low && <Pill tone="warn">迁移空间不足</Pill>}
            </span>
            <StorageVolumeMeter disk={mount} label="挂载点磁盘容量" compact />
            {checked && mount.is_same_fs_as_current && <small className="muted">与当前媒体库位于同一文件系统</small>}
          </label>
        })}
      </div>}
  </div>
}

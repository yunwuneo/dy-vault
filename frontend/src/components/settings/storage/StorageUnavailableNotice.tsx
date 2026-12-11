import { ShieldAlert } from 'lucide-react'
import type { StorageStatusView } from '../../../api/types'
import { storageHealthCodeLabels } from '../../../utils/labels'
import { isExternalStorage } from '../../../utils/storage'
import { StoragePath } from '../../StoragePath'
import { DockerMountHint } from './DockerMountHint'

export function StorageUnavailableNotice({ storage, active, reloadDisabled, onReload, onTarget, onReset }: {
  storage: StorageStatusView; active: boolean; reloadDisabled: boolean; onReload: () => void; onTarget: () => void; onReset: () => void
}) {
  const readOnly = storage.health === 'read_only'
  const reason = storage.health_code ? storageHealthCodeLabels[storage.health_code] ?? storage.health_message : storage.health_message
  return <div className={`notice tone-${readOnly ? 'warn' : 'danger'} storage-unavailable stack`}>
    <div role="alert" className="stack">
      <div className="row wrap"><ShieldAlert size={16} aria-hidden="true" />
        <strong>{readOnly ? '媒体库为只读' : '媒体库不可访问'}</strong><StoragePath path={storage.configured_path} copy />
      </div>
      <p>{reason || '请检查硬盘连接、挂载与目录权限。'}同步、下载与导入已暂停。
        {readOnly ? '已有媒体仍可播放。' : '作品信息仍可浏览，视频与图片暂时无法加载。'}
      </p>
    </div>
    <div className="row wrap">
      <button type="button" className="button small" onClick={onReload} disabled={reloadDisabled}>重新检测</button>
      <button type="button" className="button small" onClick={onTarget} disabled={active}>更换存储位置</button>
      {isExternalStorage(storage) && <button type="button" className="text-button" onClick={onReset} disabled={active}>恢复默认路径</button>}
    </div>
    <DockerMountHint title="检查 Docker 挂载" />
  </div>
}

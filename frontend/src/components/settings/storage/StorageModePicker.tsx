import type { StorageHealth, StorageProbeView } from '../../../api/types'
import { formatBytes } from '../../../utils/format'
import { Disclosure } from '../../Disclosure'
import { Pill } from '../../ui'
import { switchImpact } from './storageState'
import type { MigrationOptions, StorageMode } from './storageState'

export function StorageModePicker({ mode, probe, options, health, archiveBytes, onMode, onOptions }: {
  mode: StorageMode; probe?: StorageProbeView; options: MigrationOptions; health: StorageHealth; archiveBytes: number
  onMode: (mode: StorageMode) => void; onOptions: (options: MigrationOptions) => void
}) {
  const blocked = health === 'offline' ? '当前媒体库不可读，无法复制已有视频。'
    : probe?.sufficient_space_for_migrate === false ? '目标空间不足，无法迁移。' : undefined
  const impact = probe?.valid ? switchImpact(probe) : undefined
  return <fieldset className="storage-mode-picker">
    <legend>选择操作方式</legend>
    <div className="storage-mode-grid">
      <div className="storage-mode-card" aria-disabled={Boolean(blocked)}>
        <label className="storage-mode-title">
          <span className="row wrap">
            <input type="radio" name="storage-mode" value="migrate" checked={mode === 'migrate'} disabled={Boolean(blocked)}
              onChange={() => onMode('migrate')} />
            迁移已有视频并切换 <Pill tone="ok">推荐</Pill>
          </span>
          <span className="storage-mode-description muted">将媒体和元数据复制到新路径，校验完成后切换。</span>
        </label>
        {blocked && <p className="muted">{blocked}</p>}
        {!blocked && mode === 'migrate' && <div className="storage-mode-sub">
          <fieldset className="stack storage-source-options">
            <legend>迁移完成后的原目录</legend>
            <label className="checkbox"><input type="radio" name="storage-source-policy" checked={options.source_policy === 'keep_source'}
              onChange={() => onOptions({ ...options, source_policy: 'keep_source' })} />
              保留作为备份（推荐）
            </label>
            <small className="muted">迁移后可在此页清理，约可释放 {formatBytes(archiveBytes)}。</small>
            <label className="checkbox"><input type="radio" name="storage-source-policy" checked={options.source_policy === 'delete_source'}
              disabled={health === 'read_only'} onChange={() => onOptions({ ...options, source_policy: 'delete_source' })} />
              校验并切换成功后自动清理
            </label>
            {health === 'read_only' && <small className="muted">源存储只读，迁移时必须保留源目录。</small>}
            {options.source_policy === 'delete_source' && <p className="notice tone-warn">自动清理会删除原目录中与新路径校验一致的文件。删除后无法撤销。迁移失败或取消时不会清理。</p>}
          </fieldset>
          <Disclosure title="高级选项" variant="ghost" lazy>
            <div className="stack">
              <label className="checkbox"><input type="checkbox" checked={options.verify_readback}
                onChange={(event) => onOptions({ ...options, verify_readback: event.target.checked })} />复制后读回并校验 SHA-256</label>
              <label className="field"><span>目标文件冲突</span>
                <select value={options.conflict_policy} onChange={(event) =>
                  onOptions({ ...options, conflict_policy: event.target.value === 'skip' ? 'skip' : 'abort' })}>
                  <option value="abort">遇到首个冲突即停止</option>
                  <option value="skip">跳过冲突并检查其他文件</option>
                </select>
              </label>
              <small className="muted">存在内容不同的同名文件时，本次迁移将无法切换。</small>
              <label className="checkbox"><input type="checkbox" checked={options.allow_missing_source_files}
                onChange={(event) => onOptions({ ...options, allow_missing_source_files: event.target.checked })} />允许跳过源盘缺失文件</label>
            </div>
          </Disclosure>
        </div>}
      </div>
      <div className="storage-mode-card tone-warn">
        <label className="storage-mode-title">
          <span className="row wrap">
            <input type="radio" name="storage-mode" value="switch_only" checked={mode === 'switch_only'} onChange={() => onMode('switch_only')} />
            仅切换存储路径（不迁移）
          </span>
          <span className="storage-mode-description muted">用于已经手动拷贝数据或挂载了已有归档盘的情况。</span>
        </label>
        {mode === 'switch_only' && <div className={`notice tone-${impact?.tone ?? 'warn'}`}>
          {impact?.message ?? '仅切换会直接使用目标目录。缺少媒体的作品将暂时无法播放。'}
        </div>}
      </div>
    </div>
  </fieldset>
}

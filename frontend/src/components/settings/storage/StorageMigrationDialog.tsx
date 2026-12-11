import { useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView, StorageProbeView, StorageStatusView } from '../../../api/types'
import { useAction } from '../../../hooks/useAction'
import { formatBytes, formatNumber } from '../../../utils/format'
import { Bytes, Dialog, ErrorNotice } from '../../ui'
import { storageDialogAutofocus, StorageRoute } from './StorageControls'
import { storageErrorDetails, switchImpact } from './storageState'
import type { MigrationOptions, StorageMode } from './storageState'

export function StorageMigrationDialog({ storage, probe, mode, options, discardStaged, blocked, onClose, onStarted, onRefresh }: {
  storage: StorageStatusView; probe: StorageProbeView; mode: StorageMode; options: MigrationOptions
  discardStaged: boolean; blocked?: string; onClose: () => void; onRefresh: () => void
  onStarted: (migration: StorageMigrationDetailView | null, storage?: StorageStatusView) => void
}) {
  const action = useAction()
  const [requirements, setRequirements] = useState({ nonEmpty: false, mismatch: false })
  const [checks, setChecks] = useState({ nonEmpty: false, mismatch: false, cleanup: false })
  const migrate = mode === 'migrate'
  const target = probe.path ?? ''
  const cleanup = migrate && options.source_policy === 'delete_source'
  const impact = switchImpact(probe)
  const nonEmpty = requirements.nonEmpty || probe.requires_non_empty_confirmation
  const mismatch = requirements.mismatch || (probe.requires_mismatch_confirmation && (!migrate || Boolean(probe.vault_id))) || (!migrate && impact.risky)
  const unconfirmed = (nonEmpty && !checks.nonEmpty) || (mismatch && !checks.mismatch) || (cleanup && !checks.cleanup)
  const reason = blocked ?? (unconfirmed ? '请勾选上方确认项。' : undefined)
  const afterMigration = probe.free_bytes == null || probe.estimated_required_bytes == null
    ? null : Math.max(0, probe.free_bytes - Math.max(0, probe.estimated_required_bytes - (probe.reserve_bytes ?? 0)))

  function submit() {
    if (reason || !target) return
    void action.run(async () => {
      const input = { target_path: target, confirm_non_empty: checks.nonEmpty, confirm_mismatch: checks.mismatch, discard_staged_uploads: discardStaged }
      try {
        if (migrate) onStarted(await api.startStorageMigration({ ...input, ...options }))
        else {
          const result = await api.switchStorage(input)
          onStarted(result.migration, result.storage)
        }
      } catch (error) {
        const details = storageErrorDetails(error)
        setRequirements((previous) => ({
          nonEmpty: previous.nonEmpty || details?.requires_non_empty_confirmation === true,
          mismatch: previous.mismatch || details?.requires_mismatch_confirmation === true,
        }))
        onRefresh()
        throw error
      }
    })
  }

  return <Dialog title={migrate ? '确认迁移媒体库' : '确认切换存储路径'} onClose={onClose} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <StorageRoute source={storage.configured_path} target={target} wrap
        targetMeta={[probe.fs_type, '可用 ' + formatBytes(probe.free_bytes)].filter(Boolean).join(' · ')} />
      <dl className="facts storage-facts">
        {migrate ? <>
          <div><dt>库中作品</dt><dd>{formatNumber(storage.works_count)} 个</dd></div>
          <div><dt>已归档媒体文件</dt><dd>{formatNumber(storage.media_files_count)} 个</dd></div>
          <div><dt>媒体总大小</dt><dd><Bytes value={storage.media_total_bytes} /></dd></div>
          <div><dt>目标空间</dt><dd><Bytes value={probe.free_bytes} />{afterMigration != null && <> → 预计约 <Bytes value={afterMigration} /></>}</dd></div>
        </> : <>
          <div><dt>目标抽样匹配</dt><dd>{formatNumber(probe.sample_matched_works)} / {formatNumber(probe.sample_checked_works)} 个</dd></div>
          <div><dt>库中已归档作品</dt><dd>{formatNumber(probe.db_ready_works_count)} 个</dd></div>
        </>}
      </dl>
      <p className={`notice tone-${migrate ? 'progress' : impact.tone}`}>{migrate
        ? '迁移期间将暂停新的同步、下载与导入。已有视频可照常浏览和播放，切换前可安全取消。'
        : impact.message + '此操作只更新媒体库位置。'}</p>
      {cleanup && <label className="checkbox"><input type="checkbox" checked={checks.cleanup} disabled={action.pending}
        onChange={(event) => setChecks({ ...checks, cleanup: event.target.checked })} />
        我了解，校验并切换成功后将删除原目录中已校验的副本，且无法撤销。
      </label>}
      {nonEmpty && <label className="checkbox"><input type="checkbox" checked={checks.nonEmpty} disabled={action.pending}
        onChange={(event) => setChecks({ ...checks, nonEmpty: event.target.checked })} />
        我确认使用含有其他文件或目录的目标路径。
      </label>}
      {mismatch && <label className="checkbox"><input type="checkbox" checked={checks.mismatch} disabled={action.pending}
        onChange={(event) => setChecks({ ...checks, mismatch: event.target.checked })} />
        {migrate ? '我确认使用归档标识与当前媒体库不同的目标路径。'
          : '我确认切换到此目录，了解其中缺少媒体的作品可能暂时无法播放。'}
      </label>}
      <ErrorNotice error={action.error} />
      <div className="actions">
        <button type="button" className="button" ref={storageDialogAutofocus} onClick={onClose} disabled={action.pending}>返回修改</button>
        <button type="button" className="button primary" onClick={submit} disabled={action.pending || Boolean(reason)}
          aria-describedby={reason ? 'storage-confirm-reason' : undefined}>
          {action.pending ? '正在提交…' : migrate ? '开始迁移' : '确认切换'}
        </button>
      </div>
      {reason && <small className="muted" id="storage-confirm-reason">{reason}</small>}
    </div>
  </Dialog>
}

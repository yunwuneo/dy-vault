import { useState } from 'react'
import { api } from '../../../api/client'
import type { StorageStatusView, StorageSwitchResponse } from '../../../api/types'
import { useAction } from '../../../hooks/useAction'
import { useResource } from '../../../hooks/useResource'
import { Dialog, ErrorNotice } from '../../ui'
import { storageDialogAutofocus, StorageRoute, StorageSubmitBlockers } from './StorageControls'
import { activeTaskMessage, storageErrorDetails, switchImpact } from './storageState'

export function ResetDefaultDialog({ storage, active, onClose, onReset, onRefresh }: {
  storage: StorageStatusView; active: boolean; onClose: () => void
  onReset: (result: StorageSwitchResponse) => void; onRefresh: () => void
}) {
  const action = useAction()
  const samePath = storage.default_path === storage.configured_path
  const probe = useResource(samePath ? null : storage.default_path, (signal) => api.probeStorage(storage.default_path, signal))
  const impact = probe.data?.valid ? switchImpact(probe.data) : undefined
  const [checks, setChecks] = useState({ nonEmpty: false, mismatch: false, discard: false })
  const [requirements, setRequirements] = useState({ nonEmpty: false, mismatch: false, staged: 0 })
  const nonEmpty = requirements.nonEmpty || Boolean(probe.data?.requires_non_empty_confirmation)
  const mismatch = requirements.mismatch || Boolean(probe.data?.requires_mismatch_confirmation || impact?.risky)
    || (!samePath && !impact && storage.media_files_count > 0)
  const staged = Math.max(requirements.staged, storage.blockers.staged_upload_batches.length)
  const tasks = activeTaskMessage(storage.blockers)
  const reason = active ? '有存储操作正在进行。' : tasks
    ?? (probe.loading ? '正在检测默认路径。' : undefined)
    ?? (staged > 0 && !checks.discard ? '请先处理上传暂存批次，或勾选放弃。' : undefined)
    ?? ((nonEmpty && !checks.nonEmpty) || (mismatch && !checks.mismatch) ? '请勾选上方确认项。' : undefined)
  function submit() {
    if (reason) return
    void action.run(async () => {
      try {
        onReset(await api.resetStorageToDefault({
          confirm_non_empty: checks.nonEmpty, confirm_mismatch: checks.mismatch, discard_staged_uploads: checks.discard,
        }))
      } catch (error) {
        const details = storageErrorDetails(error)
        setRequirements({
          nonEmpty: requirements.nonEmpty || details?.requires_non_empty_confirmation === true,
          mismatch: requirements.mismatch || details?.requires_mismatch_confirmation === true,
          staged: Array.isArray(details?.staged_batch_ids) ? details.staged_batch_ids.length : requirements.staged,
        })
        onRefresh()
        throw error
      }
    })
  }

  return <Dialog title="恢复默认路径" onClose={onClose} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <StorageRoute source={storage.configured_path} target={storage.default_path} targetMeta="部署环境中的默认媒体库" wrap />
      <p className={`notice tone-${samePath ? 'neutral' : impact?.tone ?? (probe.loading ? 'neutral' : 'warn')}`}>
        {samePath ? '默认路径与当前媒体库位置相同，恢复后将使用部署环境中的配置。'
          : '媒体库将切换到默认路径，当前目录中的文件会保留原位。'}
        {impact?.message}
      </p>
      {!samePath && !probe.loading && !impact && <p className="muted">未能读取默认目录的抽样数据，提交时服务端会检测该路径。</p>}
      {nonEmpty && <label className="checkbox"><input type="checkbox" checked={checks.nonEmpty} disabled={action.pending}
        onChange={(event) => setChecks({ ...checks, nonEmpty: event.target.checked })} />我确认使用含有其他文件或目录的默认路径。</label>}
      {mismatch && <label className="checkbox"><input type="checkbox" checked={checks.mismatch} disabled={action.pending}
        onChange={(event) => setChecks({ ...checks, mismatch: event.target.checked })} />{impact?.tone === 'ok'
          ? '我确认使用此默认路径，归档标识缺失或与当前媒体库不同。' : '我了解，默认路径中缺少媒体的作品可能暂时无法播放。'}</label>}
      <StorageSubmitBlockers active={tasks} staged={staged} discard={checks.discard} disabled={action.pending}
        onDiscard={(discard) => setChecks({ ...checks, discard })} />
      <ErrorNotice error={action.error} />
      <div className="actions">
        <button type="button" className="button" ref={storageDialogAutofocus} onClick={onClose} disabled={action.pending}>返回</button>
        <button type="button" className="button primary" onClick={submit} disabled={action.pending || Boolean(reason)}
          aria-describedby={reason ? 'storage-reset-reason' : undefined}>{action.pending ? '正在提交…' : '恢复默认路径'}</button>
      </div>
      {reason && <small className="muted" id="storage-reset-reason">{reason}</small>}
    </div>
  </Dialog>
}

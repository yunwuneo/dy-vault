import { FolderOpen, Loader2 } from 'lucide-react'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { api } from '../../../api/client'
import type { StorageMigrationDetailView, StorageMountView, StorageProbeView, StorageStatusView } from '../../../api/types'
import { useResource } from '../../../hooks/useResource'
import { ErrorNotice } from '../../ui'
import { DockerMountHint, storagePathExample } from './DockerMountHint'
import { MountCandidates } from './MountCandidates'
import { StorageSubmitBlockers } from './StorageControls'
import { StorageMigrationDialog } from './StorageMigrationDialog'
import { StorageModePicker } from './StorageModePicker'
import { StoragePathCheck } from './StoragePathCheck'
import { activeTaskMessage, defaultMigrationOptions, pathIssue, probeUsable } from './storageState'
import type { StorageMode } from './storageState'

export type StorageDraft = { mode: StorageMode; path?: string; focus?: boolean; recheck?: boolean }

export function StorageTargetForm({ storage, draft, active, reserve, onClose, onStarted, onRefresh }: {
  storage: StorageStatusView; draft: StorageDraft; active: boolean; reserve?: number; onClose: () => void; onRefresh: () => void
  onStarted: (migration: StorageMigrationDetailView | null, storage?: StorageStatusView) => void
}) {
  const mounts = useResource('storage-mounts', api.storageMounts, 'storage')
  const [path, setPath] = useState(draft.path ?? '')
  const [mode, setMode] = useState(draft.mode)
  const [options, setOptions] = useState(defaultMigrationOptions)
  const effectiveMode = storage.health === 'offline' ? 'switch_only' : mode
  const effectiveOptions = storage.health === 'read_only' ? { ...options, source_policy: 'keep_source' as const } : options
  const [selectedMount, setSelectedMount] = useState<string>()
  const [check, setCheck] = useState<{ path: string; sourcePath: string; mode: StorageMode; probe: StorageProbeView; stale?: boolean }>()
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<unknown>()
  const [showDocker, setShowDocker] = useState<boolean>()
  const [discardStaged, setDiscardStaged] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController>(null)
  const issue = pathIssue(path, storage.configured_path)
  const stale = Boolean(check && (check.stale || check.path !== path || check.mode !== effectiveMode
    || check.sourcePath !== storage.configured_path))
  const probe = check?.probe
  const activeTasks = activeTaskMessage(storage.blockers)
  const stagedCount = storage.blockers.staged_upload_batches.length
  const reason = active ? '有存储操作正在进行。' : issue
    ?? (!probe ? '请先检测路径。' : undefined)
    ?? (stale ? '检测条件已修改，请重新检测。' : undefined)
    ?? (effectiveMode === 'migrate' && probe?.sufficient_space_for_migrate === false ? '目标空间不足，无法迁移。' : undefined)
    ?? (probe && !probeUsable(probe, effectiveMode) ? '检测未通过，请修改目标路径。' : undefined)
    ?? activeTasks
    ?? (stagedCount && !discardStaged ? '请先处理上传暂存批次，或勾选放弃。' : undefined)
    ?? (checking ? '请等待路径检测完成。' : undefined)
  const dockerOpen = showDocker ?? (mounts.data?.mounts.length === 0)
  const checkRetry = useEffectEvent(detect)

  useEffect(() => {
    if (draft.focus) input.current?.focus()
    if (draft.recheck) void checkRetry()
    return () => {
      request.current?.abort()
      request.current = null
    }
  }, [draft.focus, draft.recheck])

  function invalidateCheck() {
    request.current?.abort()
    request.current = null
    setChecking(false)
    setError(undefined)
    setCheck((previous) => previous ? { ...previous, stale: true } : undefined)
  }

  function selectMount(mount: StorageMountView) {
    const prefix = mount.path.replace(/\/$/, '')
    const target = prefix + '/dy-vault'
    invalidateCheck()
    setCheck(undefined)
    setSelectedMount(mount.path)
    setPath(target)
    requestAnimationFrame(() => {
      input.current?.focus()
      input.current?.setSelectionRange(prefix.length + 1, target.length)
    })
  }

  async function detect() {
    if (issue || request.current) return
    const controller = new AbortController()
    request.current = controller
    setChecking(true)
    setError(undefined)
    try {
      const result = await api.probeStorage(path, controller.signal)
      if (controller.signal.aborted) return
      setCheck({ path, sourcePath: storage.configured_path, mode: effectiveMode, probe: result })
      if (result.valid && !result.exists) setShowDocker(true)
    } catch (error) {
      if (controller.signal.aborted) return
      setError(error)
      setCheck((previous) => previous ? { ...previous, stale: true } : undefined)
    } finally {
      if (!controller.signal.aborted) {
        request.current = null
        setChecking(false)
      }
    }
  }

  return <>
    {!active && <div id="storage-target-form" className="storage-target-form stack">
      <h3>选择目标位置</h3>
      <ErrorNotice error={mounts.error} retry={mounts.reload} />
      {mounts.loading && <p className="muted" role="status">正在读取挂载点…</p>}
      {mounts.data && <MountCandidates mounts={mounts.data.mounts} selected={selectedMount} requiredBytes={reserve == null ? undefined
        : Math.ceil(storage.media_total_bytes * 1.05) + reserve} onSelect={selectMount} />}
      <form className="stack" onSubmit={(event) => { event.preventDefault(); void detect() }}>
        <label className="field" htmlFor="storage-target-path"><span>目标路径</span></label>
        <div className="storage-path-input">
          <FolderOpen size={16} aria-hidden="true" />
          <input ref={input} id="storage-target-path" className="mono" inputMode="url" spellCheck={false} autoComplete="off"
            value={path} placeholder={storagePathExample} maxLength={1024} aria-invalid={Boolean(path && issue)}
            aria-describedby="storage-path-help" onChange={(event) => {
              invalidateCheck()
              setPath(event.target.value)
              setSelectedMount(undefined)
            }} />
          <button type="submit" className="button" disabled={Boolean(issue) || checking}>
            {checking && <Loader2 className="storage-spin" size={15} aria-hidden="true" />}
            {checking ? '检测中…' : '检测路径'}
          </button>
        </div>
        <small className={path && issue ? 'tone-warn storage-tone-text' : 'muted'} id="storage-path-help">
          {path && issue ? issue : '可在挂载点后填写子目录，不存在时会自动创建。'}
        </small>
      </form>
      <DockerMountHint open={dockerOpen} onOpenChange={setShowDocker} />
      <ErrorNotice error={error} retry={issue ? undefined : () => void detect()} />
      {probe && <>
        <h3>检测结果</h3>
        <StoragePathCheck input={check.path} probe={probe} mode={effectiveMode} stale={stale} />
      </>}
      <StorageModePicker mode={effectiveMode} probe={check?.path === path && check.sourcePath === storage.configured_path ? probe : undefined}
        options={effectiveOptions}
        health={storage.health} archiveBytes={storage.media_total_bytes}
        onMode={(next) => { invalidateCheck(); setMode(next) }} onOptions={setOptions} />
      <StorageSubmitBlockers active={activeTasks} staged={stagedCount} discard={discardStaged} onDiscard={setDiscardStaged} />
      <div className="actions">
        <button type="button" className="button" onClick={onClose}>取消</button>
        <button type="button" className="button primary" disabled={Boolean(reason)}
          aria-describedby={reason ? 'storage-target-reason' : undefined} onClick={() => setConfirm(true)}>
          {effectiveMode === 'migrate' ? '开始迁移…' : '切换存储路径…'}
        </button>
        {reason && <small className="muted storage-target-reason" id="storage-target-reason">{reason}</small>}
      </div>
    </div>}
    {confirm && probe && <StorageMigrationDialog storage={storage} probe={probe} mode={effectiveMode} options={effectiveOptions}
      discardStaged={discardStaged} blocked={reason} onClose={() => setConfirm(false)} onStarted={onStarted} onRefresh={onRefresh} />}
  </>
}

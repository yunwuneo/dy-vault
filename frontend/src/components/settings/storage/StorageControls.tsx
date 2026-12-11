import { ArrowRight, Info } from 'lucide-react'
import { StoragePath } from '../../StoragePath'

export function storageDialogAutofocus(button: HTMLButtonElement | null) {
  if (button) button.autofocus = true
}

export function StorageRoute({ source, target, targetMeta, compact = false, wrap = false }: {
  source: string; target: string; targetMeta?: string; compact?: boolean; wrap?: boolean
}) {
  return <div className="storage-route" data-compact={compact || undefined}>
    <div className="storage-route-node">
      <small className="muted">原路径</small>
      <StoragePath path={source} copy compact={compact} wrap={wrap} />
    </div>
    <ArrowRight size={16} strokeWidth={1.65} aria-hidden="true" />
    <div className="storage-route-node target">
      <small className="muted">目标路径</small>
      <StoragePath path={target} copy compact={compact} wrap={wrap} />
      {targetMeta && <small className="muted">{targetMeta}</small>}
    </div>
  </div>
}

export function StorageSubmitBlockers({ active, staged, discard, onDiscard, disabled }: {
  active?: string; staged: number; discard: boolean; onDiscard: (checked: boolean) => void; disabled?: boolean
}) {
  return <>
    {active && <div className="notice tone-neutral row wrap" role="status"><Info size={15} aria-hidden="true" />{active}</div>}
    {staged > 0 && <label className="checkbox">
      <input type="checkbox" checked={discard} onChange={(event) => onDiscard(event.target.checked)} disabled={disabled} />
      放弃 {staged} 个待提交的上传暂存批次以继续
    </label>}
  </>
}

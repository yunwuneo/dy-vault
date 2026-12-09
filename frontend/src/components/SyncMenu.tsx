import { RefreshCw } from 'lucide-react'
import { useRef } from 'react'
import { api, ApiError } from '../api/client'
import { useAction } from '../hooks/useAction'
import { errorText } from '../utils/labels'
import { refreshAfterJob, useVault } from './Layout/VaultProvider'

export function SyncMenu({ collectionId, removed }: { collectionId?: number; removed?: boolean }) {
  const { account, listJob, updateJob, notify } = useVault()
  const action = useAction()
  const menu = useRef<HTMLDetailsElement>(null)
  const disabled = removed || account?.auth_status !== 'active' || Boolean(listJob) || action.pending
  const title = removed ? '源收藏夹已移除，保留本地只读快照'
    : account?.auth_status !== 'active' ? '账号就绪后可同步' : listJob ? '已有列表同步任务' : undefined
  function submit(mode: 'incremental' | 'deep') {
    if (!account || disabled) return
    if (menu.current) menu.current.open = false
    void action.run(async () => {
      try {
        const job = await api.trigger(collectionId === undefined
          ? { account_id: account.id, scope: 'collections', mode, collection_id: null }
          : { account_id: account.id, scope: 'single_collection', mode, collection_id: collectionId })
        updateJob(job)
        notify(`同步任务 #${job.id} 已入队`)
      } catch (error) {
        notify(error instanceof ApiError ? errorText(error.code, error.message) : '无法提交同步任务', 'danger')
      } finally {
        refreshAfterJob()
      }
    })
  }
  const label = collectionId ? '同步此夹' : '同步收藏夹'
  return disabled ? <button className="button" type="button" disabled title={title}><RefreshCw size={14} />{label}</button>
    : <details ref={menu} className="popover" onKeyDown={(event) => {
      if (event.key === 'Escape' && menu.current?.open) { menu.current.open = false; event.stopPropagation() }
    }}>
      <summary className="button"><RefreshCw size={14} />{label}</summary>
      <div className="popover-panel">
        <button className="button flat" onClick={() => submit('incremental')}>增量同步</button>
        <button className="button flat" onClick={() => submit('deep')}>深度对账</button>
      </div>
    </details>
}

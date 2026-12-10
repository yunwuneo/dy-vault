import { useState } from 'react'
import { api, ApiError } from '../../api/client'
import type { AccountView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { useVault } from '../Layout/VaultProvider'
import { AccountBadge } from '../AccountBadge'
import { Dialog, ErrorNotice } from '../ui'

const referenceLabels: Record<string, string> = {
  work_relations: '作品关联', collections: '收藏夹', sync_cursors: '同步游标',
  sync_jobs: '同步任务', download_tasks: '下载任务', notification_channels: '告警推送通道',
}

export function CreateAccountDialog({ close, created, first }: {
  close: () => void; created: (account: AccountView, importCookie: boolean) => void; first: boolean
}) {
  const action = useAction()
  const [label, setLabel] = useState(first ? '主账号' : '')
  function create(importCookie: boolean) {
    if (!label.trim()) return
    void action.run(async () => {
      const account = await api.createAccount({ label: label.trim() })
      created(account, importCookie)
    })
  }
  return <Dialog title="新增抖音账号" onClose={close} dismissible={!action.pending}>
    <form className="dialog-body stack" onSubmit={(event) => {
      event.preventDefault()
      create(true)
    }}>
      <label className="field">账号展示名<input autoFocus required maxLength={128} value={label} disabled={action.pending}
        onChange={(event) => setLabel(event.target.value)} /></label>
      <ErrorNotice error={action.error} />
      <div className="actions wrap">
        <button className="button" type="button" onClick={close} disabled={action.pending}>取消</button>
        <button className="button" type="button" onClick={() => create(false)} disabled={!label.trim() || action.pending}>仅创建</button>
        <button className="button primary" type="submit" disabled={!label.trim() || action.pending}>创建并导入 Cookie</button>
      </div>
    </form>
  </Dialog>
}

export function ArchiveAccountDialog({ account, close }: { account: AccountView; close: () => void }) {
  const { updateAccount, notify } = useVault()
  const action = useAction()
  return <Dialog title="停用并归档账号" onClose={close} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <AccountBadge account={account} size="md" label />
      <p><strong>归档会清除已保存的加密 Cookie 和此账号的自动重试计划，并关闭定时同步。</strong></p>
      <p>已落盘媒体、历史作品关联、收藏夹快照和任务记录仍可浏览。</p>
      <ErrorNotice error={action.error} />
      <div className="actions"><button type="button" className="button" onClick={close} disabled={action.pending}>取消</button>
        <button type="button" className="button danger" disabled={action.pending} onClick={() => void action.run(async () => {
          updateAccount(await api.accountAction(account.id, 'archive'))
          invalidate('stats', 'library', 'collections', 'jobs', 'downloads', 'events', 'notifications')
          notify('账号已归档')
          close()
        })}>确认停用并归档</button></div>
    </div>
  </Dialog>
}

export function DeleteAccountDialog({ account, close, archive }: {
  account: AccountView; close: () => void; archive: () => void
}) {
  const { notify } = useVault()
  const action = useAction()
  const conflict = action.error instanceof ApiError && action.error.code === 'ACCOUNT_HAS_DATA' ? action.error : undefined
  const details = conflict?.details
  const references = details && typeof details === 'object' && !Array.isArray(details) ? details.references : undefined
  const linked = references && typeof references === 'object' && !Array.isArray(references)
    ? Object.entries(references).filter(([, count]) => typeof count === 'number' && count > 0) : []
  const blocked = !account.can_delete || Boolean(conflict)
  return <Dialog title="彻底删除账号" onClose={close} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <AccountBadge account={account} size="md" label />
      <p>此操作会永久移除此账号及凭据。仅允许删除没有任何归档数据或任务等关联记录的账号。</p>
      {blocked && <div className="notice tone-warn" role="alert"><div className="stack tight">
        <p>此账号已有历史关联，无法彻底删除。{!account.is_archived && '可改为归档账号并保留记录。'}</p>
        {linked.length > 0 && <ul className="row wrap">{linked.map(([key, count]) =>
          <li key={key}>{referenceLabels[key] ?? key} {String(count)} 项</li>)}</ul>}
      </div></div>}
      {!conflict && <ErrorNotice error={action.error} />}
      <div className="actions wrap"><button type="button" className="button" onClick={close} disabled={action.pending}>取消</button>
        {blocked && !account.is_archived && <button type="button" className="button" disabled={action.pending} onClick={archive}>改为归档此账号</button>}
        {!blocked && <button type="button" className="button danger" disabled={action.pending} onClick={() => void action.run(async () => {
          await api.deleteAccount(account.id)
          invalidate('accounts', 'stats', 'library', 'collections', 'jobs', 'downloads', 'events', 'notifications')
          notify('账号已删除')
          close()
        })}>确认彻底删除</button>}</div>
    </div>
  </Dialog>
}

import { RefreshCw } from 'lucide-react'
import { useRef } from 'react'
import { api, ApiError } from '../api/client'
import type { AccountView } from '../api/types'
import { useAction } from '../hooks/useAction'
import { accountLabel } from '../utils/accounts'
import { errorText } from '../utils/labels'
import { AccountBadge } from './AccountBadge'
import { refreshAfterJob, useVault } from './Layout/VaultProvider'

export function SyncMenu({ collectionId, accountId, removed, quick, quickLabel }: {
  collectionId?: number; accountId?: number; removed?: boolean; quick?: boolean; quickLabel?: string
}) {
  const { nonArchivedAccounts, selectedAccountId, accountMap, listJobForAccount, updateJob, notify } = useVault()
  const action = useAction()
  const menu = useRef<HTMLDetailsElement>(null)
  const scopeId = accountId ?? selectedAccountId
  const targets = scopeId === undefined ? nonArchivedAccounts : [accountMap.get(scopeId)].filter((account) => account !== undefined)
  const aggregate = scopeId === undefined && targets.length >= 2
  const idle = targets.filter((account) => account.auth_status === 'active' && !account.is_archived && !listJobForAccount(account.id))
  const disabledReason = (account?: AccountView) => removed ? '源收藏夹已移除，保留本地只读快照'
    : account?.is_archived ? '已归档账号只读' : account?.auth_status !== 'active' ? '账号就绪后可同步'
      : listJobForAccount(account.id) ? '已有列表同步任务' : undefined
  function submit(accounts: AccountView[], mode: 'incremental' | 'deep') {
    if (menu.current) menu.current.open = false
    void action.run(async () => {
      let queued = 0
      let lastId: number | undefined
      for (const account of accounts) {
        try {
          const job = await api.trigger(collectionId === undefined
            ? { account_id: account.id, scope: quick ? 'all' : 'collections', mode, collection_id: null }
            : { account_id: account.id, scope: 'single_collection', mode, collection_id: collectionId })
          updateJob(job)
          queued += 1
          lastId = job.id
        } catch (error) {
          notify(`${accountLabel(account)} · ${error instanceof ApiError ? errorText(error.code, error.message) : '无法提交同步任务'}`, 'warn')
        }
      }
      if (queued === accounts.length && queued > 0) notify(queued === 1 ? `同步任务 #${lastId} 已入队` : `${queued} 个账号的同步任务已入队`)
      else if (queued > 0) notify(`${queued} 个账号的同步任务已入队，${accounts.length - queued} 个账号提交失败。`, 'warn')
      refreshAfterJob()
    })
  }
  const label = quick ? quickLabel ?? '立即执行增量同步' : collectionId ? '同步此夹' : '同步收藏夹'
  const trigger = <><RefreshCw size={quick ? 15 : 14} />{(!quick || quickLabel) && label}</>
  const className = quick ? quickLabel ? 'button glass-pill' : 'button icon-button flat' : 'button'
  const reason = disabledReason(targets[0])
  if (!aggregate && (quick || Boolean(reason) || action.pending)) {
    return <button className={className} type="button" aria-label={label} title={reason ?? label} disabled={Boolean(reason) || action.pending}
      onClick={() => submit(targets, 'incremental')}>{trigger}</button>
  }
  return <details ref={menu} className="popover account-sync-menu" onKeyDown={(event) => {
    if (event.key === 'Escape' && menu.current?.open) {
      menu.current.open = false
      menu.current.querySelector('summary')?.focus()
      event.stopPropagation()
    }
  }}>
    <summary className={className} aria-label={label} title={label}>{trigger}</summary>
    <div className="popover-panel">
      {targets.map((account) => <div key={account.id} className="stack tight">
        {aggregate && <AccountBadge account={account} label />}
        <div className="row wrap">
          <button type="button" className="button flat small" disabled={Boolean(disabledReason(account)) || action.pending}
            title={disabledReason(account)} onClick={() => submit([account], 'incremental')}>增量同步</button>
          {!quick && <button type="button" className="button flat small" disabled={Boolean(disabledReason(account)) || action.pending}
            title={disabledReason(account)} onClick={() => submit([account], 'deep')}>深度对账</button>}
        </div>
      </div>)}
      {aggregate && idle.length >= 2 && <button type="button" className="button small" disabled={action.pending}
        onClick={() => submit(idle, 'incremental')}>同步全部正常账号 ({idle.length})</button>}
    </div>
  </details>
}

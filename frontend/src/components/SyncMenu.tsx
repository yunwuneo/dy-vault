import { RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { AccountView } from '../api/types'
import { useAction } from '../hooks/useAction'
import { accountLabel } from '../utils/accounts'
import { errorText } from '../utils/labels'
import { AccountBadge } from './AccountBadge'
import { refreshAfterJob, useVault } from './Layout/VaultProvider'

export function SyncMenu({ collectionId, creatorId, accountId, scope, removed, quick, quickLabel, iconLabel, blocked }: {
  creatorId?: number; scope?: 'creators' | 'single_creator'; blocked?: string;
  collectionId?: number; accountId?: number; removed?: boolean; quick?: boolean; quickLabel?: string; iconLabel?: string
}) {
  const { nonArchivedAccounts, selectedAccountId, accountMap, listJobForAccount, updateJob, notify, writePause } = useVault()
  const action = useAction()
  const menu = useRef<HTMLDetailsElement>(null)
  const deepConfirmButton = useRef<HTMLButtonElement>(null)
  const [confirm, setConfirm] = useState<AccountView>()
  useEffect(() => {
    if (confirm) deepConfirmButton.current?.focus()
  }, [confirm])
  const creatorSync = creatorId !== undefined || scope === 'creators' || scope === 'single_creator'
  const scopeId = accountId ?? selectedAccountId
  const targets = scopeId === undefined ? nonArchivedAccounts : [accountMap.get(scopeId)].filter((account) => account !== undefined)
  const aggregate = scopeId === undefined && targets.length >= 2
  const idle = targets.filter((account) => account.auth_status === 'active' && !account.is_archived && !listJobForAccount(account.id))
  const disabledReason = (account?: AccountView) => writePause?.message ?? blocked ?? (removed ? '源收藏夹已移除，保留本地只读快照'
    : account?.is_archived ? '已归档账号只读' : account?.auth_status !== 'active' ? '账号就绪后可同步'
      : listJobForAccount(account.id) ? '已有列表同步任务' : undefined)
  function submit(accounts: AccountView[], mode: 'incremental' | 'deep') {
    if (writePause) return
    setConfirm(undefined)
    if (menu.current) menu.current.open = false
    void action.run(async () => {
      let queued = 0
      let lastId: number | undefined
      for (const account of accounts) {
        try {
          const job = creatorId !== undefined ? await api.syncCreator(creatorId, mode)
            : await api.trigger(collectionId === undefined
              ? { account_id: account.id, scope: scope === 'creators' ? 'creators' : quick ? 'all' : 'collections', mode }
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
  const label = quick ? quickLabel ?? '立即执行增量同步' : creatorSync ? '同步博主' : collectionId ? '同步此夹' : '同步收藏夹'
  const accessibleLabel = iconLabel ?? label
  const trigger = <><RefreshCw size={quick ? 15 : 14} />{(!quick || quickLabel) && label}</>
  const className = quick ? quickLabel ? 'button glass-pill' : 'button icon-button flat' : 'button'
  const reason = disabledReason(targets[0])
  if (writePause || (!aggregate && (quick || Boolean(reason) || action.pending))) {
    return <button className={className} type="button" aria-label={accessibleLabel}
      title={reason && iconLabel ? `${iconLabel} · ${reason}` : reason ?? accessibleLabel} disabled={Boolean(reason) || action.pending}
      onClick={() => submit(targets, 'incremental')}>{trigger}</button>
  }
  return <details ref={menu} className="popover account-sync-menu" onToggle={(event) => { if (!event.currentTarget.open) setConfirm(undefined) }} onKeyDown={(event) => {
    if (event.key === 'Escape' && menu.current?.open) {
      if (confirm) { setConfirm(undefined); menu.current.querySelector('summary')?.focus(); event.stopPropagation(); return }
      menu.current.open = false
      menu.current.querySelector('summary')?.focus()
      event.stopPropagation()
    }
  }}>
    <summary className={className} aria-label={accessibleLabel} title={accessibleLabel}>{trigger}</summary>
    <div className="popover-panel">
      {confirm ? <div className="stack tight">
        <p className="text-warn">深度全量会遍历全部作品，请求较多，建议低频使用。</p>
        <div className="row wrap"><button ref={deepConfirmButton} type="button" className="button primary small" disabled={Boolean(disabledReason(confirm))}
          onClick={() => submit([confirm], 'deep')}>确认深度全量</button>
          <button type="button" className="button flat small" onClick={() => { setConfirm(undefined); menu.current?.querySelector('summary')?.focus() }}>返回</button></div>
      </div> : <>
      {targets.map((account) => <div key={account.id} className="stack tight">
        {aggregate && <AccountBadge account={account} label />}
        <div className="row wrap">
          <button type="button" className="button flat small" disabled={Boolean(disabledReason(account)) || action.pending}
            title={disabledReason(account)} onClick={() => submit([account], 'incremental')}>增量同步</button>
          {!quick && <button type="button" className="button flat small" disabled={Boolean(disabledReason(account)) || action.pending}
            title={disabledReason(account)} onClick={() => creatorSync ? setConfirm(account) : submit([account], 'deep')}>{creatorSync ? '深度全量' : '深度对账'}</button>}
        </div>
      </div>)}
      {aggregate && idle.length >= 2 && <button type="button" className="button small" disabled={action.pending}
        onClick={() => submit(idle, 'incremental')}>同步全部正常账号 ({idle.length})</button>}
      </>}
    </div>
  </details>
}

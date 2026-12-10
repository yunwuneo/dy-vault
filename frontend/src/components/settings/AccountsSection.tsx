import { Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { AccountView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { compareAccountStatus, isAccountAlert, withAccountParam } from '../../utils/accounts'
import { AccountBadge } from '../AccountBadge'
import { useVault } from '../Layout/VaultProvider'
import { ErrorNotice, Pill, Time } from '../ui'
import { AccountCard } from './AccountCard'
import { ArchiveAccountDialog, DeleteAccountDialog } from './AccountDialogs'

function ArchivedAccount({ account, highlighted, remove }: { account: AccountView; highlighted: boolean; remove: () => void }) {
  const { updateAccount, notify } = useVault()
  const action = useAction()
  return <article id={`account-${account.id}`} className={`account-card archived-account stack tight${highlighted ? ' account-highlight' : ''}`}>
    <div className="spread wrap">
      <div className="stack tight"><AccountBadge account={account} size="md" label />
        <small className="muted">归档于 <Time value={account.archived_at} mode="short" /> · {account.works_count} 个作品 · {account.collections_count} 个收藏夹</small>
      </div>
      <div className="row wrap">
        <Link className="button small" to={withAccountParam('/', account.id)}>浏览历史作品</Link>
        <button type="button" className="button small" disabled={action.pending} onClick={() => void action.run(async () => {
          updateAccount(await api.accountAction(account.id, 'unarchive'))
          invalidate('stats', 'collections', 'jobs', 'downloads', 'notifications')
          notify('账号已恢复。重新导入 Cookie 后可启用同步。', 'neutral')
        })}>恢复账号</button>
        <button type="button" className="button small" disabled={action.pending || !account.can_delete} onClick={remove}
          title={account.can_delete ? undefined : '不可变归档保留已关联的作品、任务及历史记录'}>彻底删除</button>
      </div>
    </div>
    {!account.can_delete && <small className="muted">此账号仍有归档或历史关联，无法彻底删除。</small>}
    <ErrorNotice error={action.error} />
  </article>
}

export function AccountsSection({ focusId, focusKey, onCreate, onImport }: {
  focusId?: number; focusKey?: string; onCreate: () => void; onImport: (account: AccountView) => void
}) {
  const { accounts, nonArchivedAccounts, archivedAccounts } = useVault()
  const [expansion, setExpansion] = useState<{ key?: string; overrides: Record<number, boolean> }>({ overrides: {} })
  const [highlight, setHighlight] = useState<{ id: number; key?: string }>()
  const [dialog, setDialog] = useState<{ type: 'archive' | 'delete'; account: AccountView }>()
  const priority = [...nonArchivedAccounts].filter(({ auth_status }) => isAccountAlert(auth_status)).sort(compareAccountStatus)[0]
  const defaultOpen = focusId ?? (nonArchivedAccounts.length === 1 ? nonArchivedAccounts[0]?.id : priority?.id)
  const focusReady = focusId !== undefined && Boolean(accounts.data?.some(({ id }) => id === focusId))
  const focusArchived = archivedAccounts.some(({ id }) => id === focusId)
  const archiveOpen = focusArchived || nonArchivedAccounts.length === 0
  const highlighted = (id: number) => highlight?.key === focusKey && highlight?.id === id

  useEffect(() => {
    if (!focusReady || focusId === undefined) return
    const animation = requestAnimationFrame(() => {
      const target = document.getElementById(`account-${focusId}`)
      target?.scrollIntoView({ block: 'center' })
      setHighlight({ id: focusId, key: focusKey })
    })
    const timer = setTimeout(() => setHighlight(undefined), 2200)
    return () => {
      cancelAnimationFrame(animation)
      clearTimeout(timer)
    }
  }, [focusReady, focusId, focusKey, focusArchived])

  return <section className="panel stack" id="account" aria-labelledby="account-title">
    <div className="panel-heading"><h2 id="account-title">账号管理</h2>
      <button type="button" className="button primary small" onClick={onCreate}><Plus size={15} />新增账号</button>
    </div>
    <ErrorNotice error={accounts.error} retry={accounts.reload} />
    {accounts.loading && <p className="muted" role="status">正在读取账号状态…</p>}
    {accounts.data?.length === 0 && <div className="notice tone-neutral row wrap">
      <Pill>待配置</Pill><span>新增账号并导入抖音 Cookie 后，即可同步点赞与收藏。</span>
    </div>}
    {nonArchivedAccounts.map((account) => {
      const expanded = (expansion.key === focusKey ? expansion.overrides[account.id] : undefined) ?? defaultOpen === account.id
      return <AccountCard key={account.id} account={account} expanded={expanded} highlighted={highlighted(account.id)}
        toggle={() => setExpansion((current) => ({ key: focusKey,
          overrides: { ...(current.key === focusKey ? current.overrides : {}), [account.id]: !expanded } }))}
        importCookie={() => onImport(account)} archive={() => setDialog({ type: 'archive', account })}
        remove={() => setDialog({ type: 'delete', account })} />
    })}
    {archivedAccounts.length > 0 && <details className="inline-details" open={archiveOpen} key={focusArchived ? focusKey : 'archived'}>
      <summary>已归档账号 ({archivedAccounts.length})</summary>
      <div className="stack">{archivedAccounts.map((account) => <ArchivedAccount key={account.id} account={account}
        highlighted={highlighted(account.id)} remove={() => setDialog({ type: 'delete', account })} />)}</div>
    </details>}
    {dialog?.type === 'archive' && <ArchiveAccountDialog account={dialog.account} close={() => setDialog(undefined)} />}
    {dialog?.type === 'delete' && <DeleteAccountDialog account={accounts.data?.find(({ id }) => id === dialog.account.id) ?? dialog.account} close={() => setDialog(undefined)}
      archive={() => setDialog({ type: 'archive', account: dialog.account })} />}
  </section>
}

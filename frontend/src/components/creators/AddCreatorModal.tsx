import { useId, useState } from 'react'
import { Link, useNavigate, useOutletContext } from 'react-router-dom'
import type { FollowingItem } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { positiveId } from '../../utils/safety'
import { AccountBadge } from '../AccountBadge'
import { AccountSelect } from '../AccountSelect'
import { useVault } from '../Layout/VaultProvider'
import { Dialog } from '../ui'
import { FollowingTab } from './FollowingTab'
import { LinkTab } from './LinkTab'
import { creatorHref } from './creatorStatus'

export type AddCreatorTab = 'following' | 'link'
const accountPreference = 'dy_vault_creator_account'

export function AddCreatorModal({ onClose, initialTab }: { onClose: () => void; initialTab: AddCreatorTab }) {
  const { nonArchivedAccounts, selectedAccountId } = useVault()
  const openIngest = useOutletContext<(text?: string) => void>()
  const navigate = useNavigate()
  const followingAction = useAction()
  const linkAction = useAction()
  const busy = followingAction.pending || linkAction.pending
  const [tab, setTab] = useState(initialTab)
  const [checked, setChecked] = useState(new Map<string, FollowingItem>())
  const [chosen, setChosen] = useState(() => {
    let last: number | undefined
    try { last = positiveId(sessionStorage.getItem(accountPreference)) } catch { /* Storage may be disabled. */ }
    return selectedAccountId ?? last
  })
  const id = useId()
  const account = nonArchivedAccounts.find(({ id }) => id === chosen) ?? (nonArchivedAccounts.length === 1 ? nonArchivedAccounts[0] : undefined)
  function changeAccount(next?: number) {
    if (next === account?.id) return
    if (checked.size > 0 && !window.confirm('切换账号会清空当前已勾选的关注博主。继续切换？')) return
    setChecked(new Map())
    setChosen(next)
    followingAction.setError(undefined)
    linkAction.setError(undefined)
    try { if (next) sessionStorage.setItem(accountPreference, String(next)) } catch { /* Storage may be disabled. */ }
  }
  return <Dialog title="添加博主" className="creator-add-dialog" onClose={onClose} dismissible={!busy}>
    <div className="dialog-body stack">
      <div className="segmented creator-add-tabs" role="tablist" aria-label="添加方式" onKeyDown={(event) => {
        if (busy || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
        event.preventDefault()
        const next = event.key === 'Home' ? 'following' : event.key === 'End' ? 'link' : tab === 'following' ? 'link' : 'following'
        setTab(next)
        document.getElementById(`${id}-tab-${next}`)?.focus()
      }}>
        {(['following', 'link'] as const).map((item) => <button key={item} type="button" role="tab" id={`${id}-tab-${item}`}
          className={tab === item ? 'selected' : ''}
          aria-selected={tab === item} aria-controls={`${id}-panel-${item}`} tabIndex={tab === item ? 0 : -1}
          disabled={busy} onClick={() => setTab(item)}>{item === 'following' ? '从关注列表导入' : '粘贴主页链接'}</button>)}
      </div>
      <div className="row wrap"><span>账号</span>
        {nonArchivedAccounts.length === 1 && account ? <AccountBadge account={account} label />
          : <AccountSelect accounts={nonArchivedAccounts} value={account?.id} label="目标抖音账号" disabled={busy} onChange={changeAccount} />}
        {!nonArchivedAccounts.length && <Link to="/settings#account" onClick={onClose}>前往设置添加账号</Link>}
      </div>
      <div role="tabpanel" id={`${id}-panel-following`} aria-labelledby={`${id}-tab-following`} hidden={tab !== 'following'}>
        <FollowingTab key={account?.id} enabled={tab === 'following'} account={account} action={followingAction}
          checked={checked} setChecked={setChecked} onLinkTab={() => {
            setTab('link')
            document.getElementById(`${id}-tab-link`)?.focus()
          }} />
      </div>
      <div role="tabpanel" id={`${id}-panel-link`} aria-labelledby={`${id}-tab-link`} hidden={tab !== 'link'}>
        <LinkTab key={account?.id} account={account} action={linkAction} onBind={(creatorId, text) => {
          if (checked.size > 0 && !window.confirm('前往绑定本地博主会清空当前勾选，继续？')) return
          void navigate(`${creatorHref(creatorId)}?bind=1`, { state: { bindInput: text } })
        }} onIngest={(value) => { onClose(); openIngest(value) }} />
      </div>
    </div>
  </Dialog>
}

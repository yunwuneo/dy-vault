import type { CSSProperties } from 'react'
import { accountLabel, accountToneIndex, isArchived } from '../utils/accounts'

type Identity = { id: number; label?: string | null; nickname?: string | null; archived_at: string | null; is_archived?: boolean }

export function AccountBadge({ account, size = 'xs', label = false }: {
  account: Identity; size?: 'xs' | 'sm' | 'md' | 'lg'; label?: boolean
}) {
  const name = accountLabel(account)
  const archived = isArchived(account)
  const index = accountToneIndex(account.id)
  const style = { '--account-bg': `var(--acct-${index}-bg)`, '--account-fg': `var(--acct-${index}-fg)` } as CSSProperties
  const title = archived ? `${name} · 已归档` : name
  const mark = <span aria-hidden={label || undefined} aria-label={label ? undefined : title} role={label ? undefined : 'img'}
    className={`account-mark ${size}${archived ? ' archived' : ''}`} style={style} title={title}>{Array.from(name.trim())[0]}</span>
  return label ? <span className="account-identity">{mark}<span className="truncate">{name}{archived && ' · 已归档'}</span></span> : mark
}

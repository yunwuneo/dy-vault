import type { AccountStatus, AccountView, WorkAccountSummary } from '../api/types'
import { positiveId } from './safety'

export const isArchived = (account: Pick<AccountView, 'archived_at'> & { is_archived?: boolean }) =>
  account.is_archived ?? Boolean(account.archived_at)

export const accountToneIndex = (id: number) => id % 6

export function accountLabel(account: { id: number; label?: string | null; nickname?: string | null }) {
  return account.label?.trim() || account.nickname?.trim() || `账号 #${account.id}`
}

const statusPriority: Record<AccountStatus, number> = {
  verification_required: 5, error: 4, session_expired: 3, paused_manual: 2, unconfigured: 1, active: 0,
}

export const isAccountAlert = (status: AccountStatus) => statusPriority[status] >= 3
export const compareAccountStatus = (a: AccountView, b: AccountView) =>
  statusPriority[b.auth_status] - statusPriority[a.auth_status]

export function worstAccountStatus(accounts: AccountView[]) {
  return [...accounts].sort(compareAccountStatus)[0]?.auth_status ?? 'unconfigured'
}

const isCoolingDown = (account: AccountView, now: number) => Date.parse(account.cooldown_until ?? '') > now

export function pickActiveAccount(accounts: AccountView[], preferredId?: number) {
  const active = accounts.filter((account) => !isArchived(account) && account.auth_status === 'active')
  const preferred = active.find(({ id }) => id === preferredId)
  const now = Date.now()
  if (preferred && !isCoolingDown(preferred, now)) return preferred
  return active.find((account) => !isCoolingDown(account, now)) ?? preferred ?? active[0]
}

export function pickRetryAccount(accounts: AccountView[], owners: WorkAccountSummary[], preferredId?: number) {
  const active = accounts.filter((account) => !isArchived(account) && account.auth_status === 'active')
  const preferred = active.find(({ id }) => id === preferredId)
  const now = Date.now()
  const ready = (account: AccountView) => !isCoolingDown(account, now)
  const relationRank = (account: AccountView) => {
    const owner = owners.find(({ id }) => id === account.id)
    return owner?.has_present_relation ? 2 : owner ? 1 : 0
  }
  return preferred && ready(preferred) && relationRank(preferred) > 0 ? preferred
    : active.sort((a, b) => Number(ready(b)) - Number(ready(a)) || relationRank(b) - relationRank(a)
      || Number(b.id === preferredId) - Number(a.id === preferredId) || a.id - b.id)[0]
}

export function withAccountParam(to: string, accountId?: number) {
  const [path = '', hash] = to.split('#', 2)
  const [pathname = '', query] = path.split('?', 2)
  const params = new URLSearchParams(query)
  if (accountId !== undefined) params.set('account_id', String(accountId))
  else params.delete('account_id')
  const search = params.toString()
  return pathname + (search ? `?${search}` : '') + (hash ? `#${hash}` : '')
}

export function readAccountScope(pathname: string, search: string) {
  if (/^\/(?:settings|import|collections\/.+|creators\/.+)\/?$/i.test(pathname)) return undefined
  return positiveId(new URLSearchParams(search).get('account_id'))
}

export const accountSettingsLink = (id: number) => `/settings?focus_account=${id}#account-${id}`
export const accountCookieLink = (id: number) => `/settings?action=import-cookie&account_id=${id}`

import type { AccountView } from '../api/types'
import { useAccountScope } from '../hooks/useAccountScope'
import { accountLabel } from '../utils/accounts'
import { useVault } from './Layout/VaultProvider'

export function AccountSelect({ accounts, value, onChange, allLabel, label = '账号视角', disabled }: {
  accounts: AccountView[]; value?: number; onChange: (id?: number) => void
  allLabel?: string; label?: string; disabled?: boolean
}) {
  return <select className="account-select" aria-label={label} value={value ?? ''} disabled={disabled}
    onChange={(event) => onChange(event.target.value ? Number(event.target.value) : undefined)}>
    {allLabel && <option value="">{allLabel}</option>}
    {!allLabel && value === undefined && <option value="" disabled>选择账号</option>}
    {value !== undefined && !accounts.some(({ id }) => id === value) && <option value={value}>账号 #{value}</option>}
    {accounts.map((account) => <option key={account.id} value={account.id}>
      {accountLabel(account)}{account.is_archived ? ' · 已归档' : ''}
    </option>)}
  </select>
}

export function AccountScopeSelect() {
  const { allAccounts, showAccountContext } = useVault()
  const { selectedAccountId, setAccountScope } = useAccountScope()
  return showAccountContext ? <AccountSelect accounts={allAccounts} value={selectedAccountId} allLabel="全部账号" onChange={setAccountScope} /> : null
}

export function UnknownAccountNotice({ confirmLeaveImport }: { confirmLeaveImport: () => boolean }) {
  const { isUnknownAccount, selectedAccountId, setAccountScope } = useAccountScope()
  return isUnknownAccount ? <div className="notice tone-neutral row wrap">
    <span>未找到编号为 #{selectedAccountId} 的账号</span>
    <button type="button" className="button small" onClick={() => setAccountScope(undefined, confirmLeaveImport)}>查看全部账号</button>
  </div> : null
}

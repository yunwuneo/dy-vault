import { Activity } from 'lucide-react'
import type { AccountView } from '../../api/types'
import { useCountdown } from '../../hooks/useCountdown'
import { useVault } from '../Layout/VaultProvider'

export function ProbeButton({ account, compact = false, disabled = false }: { account: AccountView; compact?: boolean; disabled?: boolean }) {
  const { probeAccount, probePendingIds, probeUntilById } = useVault()
  const pending = probePendingIds.has(account.id)
  const checkedAt = Date.parse(account.last_health_check_at ?? '')
  const upstreamUntil = Date.parse(account.cooldown_until ?? '')
  const seconds = useCountdown(Math.max(probeUntilById.get(account.id) ?? 0, Number.isFinite(checkedAt) ? checkedAt + 10_000 : 0, upstreamUntil || 0))
  const remaining = seconds >= 60 ? `${Math.ceil(seconds / 60)}m` : `${seconds}s`
  return <button className={compact ? 'button small flat' : 'button'} type="button"
    disabled={disabled || account.is_archived || !account.credentials_updated_at || pending || seconds > 0}
    onClick={() => void probeAccount(account.id)}>
    {!compact && <Activity size={15} />}{pending ? '正在探测…' : compact ? '重新探测' : '探测登录态'}{seconds > 0 && ` (${remaining})`}
  </button>
}

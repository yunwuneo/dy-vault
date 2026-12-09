import { Activity } from 'lucide-react'
import { useCountdown } from '../../hooks/useCountdown'
import { useVault } from '../Layout/VaultProvider'

export function ProbeButton({ compact = false, disabled = false }: { compact?: boolean; disabled?: boolean }) {
  const { account, probe, probePending, probeUntil } = useVault()
  const checkedAt = Date.parse(account?.last_health_check_at ?? '')
  const upstreamUntil = Date.parse(account?.cooldown_until ?? '')
  const seconds = useCountdown(Math.max(probeUntil, Number.isFinite(checkedAt) ? checkedAt + 10_000 : 0, upstreamUntil || 0))
  return <button className={compact ? 'button small' : 'button'} type="button"
    disabled={disabled || !account?.credentials_updated_at || probePending || seconds > 0} onClick={() => void probe()}>
    {!compact && <Activity size={15} />}{probePending ? '正在探测…' : compact ? '重新探测' : '探测登录态'}{seconds > 0 && ` (${seconds}s)`}
  </button>
}

import { AlertTriangle, CheckCircle2, Circle, XCircle } from 'lucide-react'
import type { StorageProbeView } from '../../../api/types'
import { formatBytes, formatNumber } from '../../../utils/format'
import { storageFailureCodeLabels } from '../../../utils/labels'
import { StoragePath } from '../../StoragePath'
import { probeUsable } from './storageState'
import type { StorageMode } from './storageState'

type CheckTone = 'ok' | 'neutral' | 'warn' | 'danger'
type Check = { label: string; text: string; tone: CheckTone }
const checkIcon = { ok: CheckCircle2, neutral: Circle, warn: AlertTriangle, danger: XCircle }

function getChecks(probe: StorageProbeView, mode: StorageMode): Check[] {
  if (!probe.valid) {
    const code = probe.error_code ?? ''
    const scope = ['STORAGE_PATH_NOT_ALLOWED', 'STORAGE_PATH_CONFLICT', 'STORAGE_PATH_SAME_AS_CURRENT'].includes(code)
    return [{ label: scope ? '范围限制' : '目录', tone: 'danger',
      text: storageFailureCodeLabels[code] ?? probe.error_message ?? '目标路径未通过检测。' }]
  }
  const directory = probe.exists
    ? { tone: 'ok', text: '目录已存在。' } as const
    : mode === 'migrate' && probe.creatable
      ? { tone: 'ok', text: '迁移时将自动创建目标目录。' } as const
      : { tone: 'danger', text: probe.creatable ? '仅切换需要已有目录，请先创建目标目录。' : '目标目录不存在，且无法创建。请检查父目录和 Docker 挂载。' } as const
  const allowed = probe.exists ? probe.writable : probe.creatable
  const reserve = probe.reserve_bytes == null ? '' : `（含预留 ${formatBytes(probe.reserve_bytes)}）`
  const required = probe.estimated_required_bytes
  const free = probe.free_bytes
  const low = probe.sufficient_space_for_migrate === false
  const tight = !low && required != null && free != null && free < required * 1.2
  const space = mode === 'migrate' && required != null ? `，迁移预计需 ${formatBytes(required)}${reserve}` : ''
  const archive = probe.is_empty ? '空目录。'
    : `检测到 ${formatNumber(probe.existing_works_count)}${probe.works_count_truncated ? '+' : ''} 个归档作品目录。`
  const sample = probe.sample_checked_works > 0 ? `抽样匹配 ${probe.sample_matched_works} / ${probe.sample_checked_works} 个作品。` : ''
  const limits = [
    ...probe.warnings.map((code) => storageFailureCodeLabels[code] ?? code),
    probe.is_network_fs && !probe.warnings.includes('NETWORK_FILESYSTEM') ? storageFailureCodeLabels.NETWORK_FILESYSTEM : undefined,
    probe.max_file_bytes != null ? `单文件上限 ${formatBytes(probe.max_file_bytes)}。` : undefined,
    probe.supports_hardlink === false ? '文件系统不支持硬链接。' : undefined,
  ].filter(Boolean)
  return [
    { label: '目录', ...directory },
    { label: '读写权限', tone: probe.read_only_fs || !allowed ? 'danger' : 'ok',
      text: probe.read_only_fs ? '目标文件系统处于只读状态。' : allowed ? (probe.exists ? '目录可读写。' : '父目录允许创建归档。')
        : `容器进程没有写入权限（UID ${probe.service_uid} / GID ${probe.service_gid}）。` },
    { label: '可用空间', tone: mode === 'switch_only' ? 'neutral' : low ? 'danger' : tight || free == null ? 'warn' : 'ok',
      text: `${free == null ? '未能读取可用空间' : '可用 ' + formatBytes(free)}${space}。${mode === 'migrate' && tight ? '空间接近迁移需求。' : ''}` },
    { label: '已有归档', tone: probe.requires_non_empty_confirmation || (probe.requires_mismatch_confirmation && !probe.is_empty) ? 'warn' : 'neutral',
      text: `${archive}${sample}${probe.has_unrelated_entries ? '目录含归档布局之外的条目，继续前需确认。' : ''}` },
    { label: '文件系统', tone: limits.length ? 'warn' : 'neutral',
      text: [probe.fs_type ?? '文件系统未知', ...limits].join(' · ') },
    { label: '范围限制', tone: 'ok', text: '路径位于允许的存储范围内。' },
  ]
}

export function StoragePathCheck({ input, probe, mode, stale }: {
  input: string; probe: StorageProbeView; mode: StorageMode; stale: boolean
}) {
  const checks = getChecks(probe, mode)
  const warnings = checks.filter(({ tone }) => tone === 'warn').length
  const tone = stale ? 'neutral' : !probeUsable(probe, mode) ? 'danger' : warnings ? 'warn' : 'ok'
  const Icon = checkIcon[tone]
  return <div className={`storage-check tone-${tone}`} data-stale={stale || undefined}>
    <div className="storage-check-head" aria-live="polite"><Icon size={16} aria-hidden="true" />
      {stale ? '检测条件已修改，请重新检测' : tone === 'danger' ? '无法使用此路径' : warnings ? `路径可用，请留意 ${warnings} 项` : '路径可用'}
    </div>
    {probe.path && input !== probe.path && <div className="row wrap">将使用 <StoragePath path={probe.path} copy /></div>}
    <ul className="storage-check-list">
      {checks.map(({ label, text, tone: rowTone }) => {
        const RowIcon = checkIcon[rowTone]
        return <li key={label} className={`tone-${rowTone}`}><RowIcon size={14} aria-hidden="true" /><div><strong>{label}</strong>{text}</div></li>
      })}
    </ul>
  </div>
}

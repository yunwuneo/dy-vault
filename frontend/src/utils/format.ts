const integers = new Intl.NumberFormat('zh-CN')
const localTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium' })
const relative = new Intl.RelativeTimeFormat('zh-CN', { numeric: 'always' })
export const formatNumber = (value: number | null | undefined) => value == null ? '—' : integers.format(value)

export function formatBytes(value: number | null | undefined) {
  if (value == null) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const index = Math.max(0, Math.min(units.length - 1, Math.floor(Math.log(Math.max(1, value)) / Math.log(1024))))
  return `${(value / 1024 ** index).toFixed(index < 2 ? 0 : index === 4 ? 2 : 1)} ${units[index]}`
}

export const formatRate = (value: number) => `${formatBytes(value)}/s`

export function formatDuration(ms: number | null) {
  if (ms == null || ms <= 0) return ''
  const seconds = Math.floor(ms / 1000)
  const pad = (value: number) => String(value).padStart(2, '0')
  const time = `${pad(Math.floor(seconds / 60) % 60)}:${pad(seconds % 60)}`
  return seconds >= 3600 ? `${Math.floor(seconds / 3600)}:${time}` : time
}

export function formatBitrate(value: number | null) {
  if (value == null) return '—'
  return value >= 1_000_000 ? `${(value / 1_000_000).toFixed(1)} Mbps` : `${Math.round(value / 1000)} kbps`
}

export function formatCompact(value: number | null) {
  if (value == null || value < 10_000) return formatNumber(value)
  const unit = value < 100_000_000 ? 10_000 : 100_000_000
  return `${Number((value / unit).toFixed(1))}${unit === 10_000 ? '万' : '亿'}`
}

export function isoDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? null : date.toISOString()
}

export function formatTime(value: string, mode: 'date' | 'short' | 'relative' | 'full') {
  const date = new Date(value)
  if (Number.isNaN(date.valueOf())) return '—'
  const minutes = Math.trunc((date.getTime() - Date.now()) / 60_000)
  if (mode === 'relative' && minutes <= 0 && minutes > -1440) {
    if (minutes === 0) return '刚刚'
    return minutes > -60 ? relative.format(minutes, 'minute') : relative.format(Math.ceil(minutes / 60), 'hour')
  }
  if (mode === 'date' || mode === 'short') {
    const day = `${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
    return mode === 'short' && date.getFullYear() === new Date().getFullYear() ? day : `${date.getFullYear()}-${day}`
  }
  return localTime.format(date)
}

export const shortHash = (value: string) => value.length > 16 ? `${value.slice(0, 8)}…${value.slice(-8)}` : value

export function formatFutureCountdown(seconds: number) {
  if (seconds <= 0) return '即将自动重试…'
  if (seconds < 60) return `${seconds} 秒后自动重试`
  if (seconds < 3600) return `约 ${Math.ceil(seconds / 60)} 分钟后自动重试`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时 ${Math.floor(seconds / 60) % 60} 分后自动重试`
  return `${Math.floor(seconds / 86400)} 天 ${Math.floor(seconds / 3600) % 24} 小时后自动重试`
}

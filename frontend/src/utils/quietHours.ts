import type { QuietHoursWindow } from '../api/types'

export const MAX_QUIET_HOURS_WINDOWS = 3
export const DEFAULT_RECOMMENDED_WINDOW: QuietHoursWindow = { start: '01:00', end: '08:00' }

export function getBrowserTzOffsetMinutes() {
  const offset = -new Date().getTimezoneOffset()
  return Object.is(offset, -0) ? 0 : offset
}

export function parseQuietMinutes(value: string): number | null {
  if (!/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(value)) return null
  const [hours = 0, minutes = 0] = value.split(':').map(Number)
  return hours * 60 + minutes
}

export function isOvernightWindow(window: QuietHoursWindow) {
  const start = parseQuietMinutes(window.start)
  const end = parseQuietMinutes(window.end)
  return start !== null && end !== null && end < start
}

export function windowDurationMinutes(window: QuietHoursWindow): number | null {
  const start = parseQuietMinutes(window.start)
  const end = parseQuietMinutes(window.end)
  if (start === null || end === null || start === end) return null
  return end > start ? end - start : 1440 - start + end
}

export function formatWindowDuration(minutes: number) {
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  if (hours && remainder) return `${hours} 小时 ${remainder} 分`
  if (hours) return `${hours} 小时`
  return `${remainder} 分钟`
}

export function formatUtcOffset(offsetMinutes: number) {
  const sign = offsetMinutes < 0 ? '-' : '+'
  const absolute = Math.abs(offsetMinutes)
  return `UTC${sign}${String(Math.floor(absolute / 60)).padStart(2, '0')}:${String(absolute % 60).padStart(2, '0')}`
}

const cityHints: Record<number, string> = { 0: 'UTC', 480: '北京/上海', 540: '东京', '-480': '洛杉矶', '-300': '纽约' }
const extraOffsets = [-570, -210, 210, 270, 330, 345, 390, 525, 570, 630, 765, 825]
export const QUIET_TZ_OPTIONS = Array.from(new Set([
  ...Array.from({ length: 27 }, (_, index) => (index - 12) * 60), ...extraOffsets,
])).sort((a, b) => a - b).map((offset) => ({
  value: offset, label: `${formatUtcOffset(offset)}${cityHints[offset] ? `（${cityHints[offset]}）` : ''}`,
}))

export function pickNextQuietWindow(existing: QuietHoursWindow[]): QuietHoursWindow {
  const candidates: QuietHoursWindow[] = [
    { start: '01:00', end: '08:00' }, { start: '12:00', end: '14:00' },
    { start: '18:00', end: '20:00' }, { start: '23:00', end: '07:00' },
  ]
  return candidates.find((candidate) => !existing.some((window) => window.start === candidate.start && window.end === candidate.end)) ?? { start: '01:00', end: '08:00' }
}

export function validateQuietHours(enabled: boolean, windows: QuietHoursWindow[]) {
  const rowErrors: (string | undefined)[] = windows.map((window, index) => {
    if (!window.start || !window.end || parseQuietMinutes(window.start) === null || parseQuietMinutes(window.end) === null) return '请填写完整的开始和结束时间。'
    if (window.start === window.end) return '开始时间不能与结束时间相同。'
    const firstIdx = windows.findIndex((previous, previousIndex) => previousIndex < index && previous.start === window.start && previous.end === window.end)
    return firstIdx >= 0 ? `与第 ${firstIdx + 1} 条休眠时段重复，请修改或删除。` : undefined
  })
  let globalError: string | undefined
  if (windows.length > MAX_QUIET_HOURS_WINDOWS) globalError = '最多可配置 3 个休眠时段。'
  else if (enabled && windows.length === 0) globalError = '开启闲时休眠后至少需要配置 1 个时段。'

  const intervals = windows.flatMap((window) => {
    const start = parseQuietMinutes(window.start)
    const duration = windowDurationMinutes(window)
    if (start === null || duration === null) return []
    const end = start + duration
    return end <= 1440 ? [{ start, end }] : [{ start, end: 1440 }, { start: 0, end: end - 1440 }]
  }).sort((a, b) => a.start - b.start)
  let mergedMinutes = 0
  let mergedEnd = -1
  let hasOverlap = false
  for (const interval of intervals) {
    if (interval.start < mergedEnd) hasOverlap = true
    if (interval.start >= mergedEnd) mergedMinutes += interval.end - interval.start
    else mergedMinutes += Math.max(0, interval.end - mergedEnd)
    mergedEnd = Math.max(mergedEnd, interval.end)
  }
  if (!globalError && !rowErrors.some(Boolean) && mergedMinutes === 1440) globalError = '休眠时段已覆盖全天 24 小时，无法保存；如需长期停扫，请直接关闭「启用定时同步」。'
  const hasBlockingError = Boolean(globalError || rowErrors.some(Boolean))
  return { rowErrors, globalError, hasOverlap: hasOverlap && mergedMinutes < 1440, mergedMinutes, hasBlockingError }
}

const quietTimeFormat = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const quietFullFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', hourCycle: 'h23' })

export function formatQuietEndsAt(untilIso: string | null | undefined): { time: string; full: string } | null {
  if (!untilIso) return null
  const date = new Date(untilIso)
  if (Number.isNaN(date.getTime())) return null
  return { time: quietTimeFormat.format(date), full: quietFullFormat.format(date) }
}

export function formatQuietSummary(windows: QuietHoursWindow[]) {
  if (windows.length !== 1) return `已设 ${windows.length} 段休眠`
  const window = windows[0]
  if (!window) return '已设 0 段休眠'
  return `休眠 ${window.start}–${isOvernightWindow(window) ? '次日 ' : ''}${window.end}`
}

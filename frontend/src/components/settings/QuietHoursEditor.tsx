import { Globe, Moon, Plus, Trash2 } from 'lucide-react'
import { useId, useRef } from 'react'
import type { QuietHoursWindow } from '../../api/types'
import { DEFAULT_RECOMMENDED_WINDOW, MAX_QUIET_HOURS_WINDOWS, QUIET_TZ_OPTIONS, formatUtcOffset, formatWindowDuration, getBrowserTzOffsetMinutes, isOvernightWindow, pickNextQuietWindow, validateQuietHours, windowDurationMinutes } from '../../utils/quietHours'

type QuietHoursValue = { enabled: boolean; windows: QuietHoursWindow[]; tzOffsetMinutes: number }
type Props = QuietHoursValue & {
  syncEnabled: boolean
  disabled: boolean
  onChange: (next: QuietHoursValue) => void
}

export function QuietHoursEditor({ enabled, windows, tzOffsetMinutes, syncEnabled, disabled, onChange }: Props) {
  const id = useId()
  const headingId = `${id}-heading`
  const hintId = `${id}-hint`
  const tzId = `${id}-tz`
  const startInputs = useRef<(HTMLInputElement | null)[]>([])
  const emptyButton = useRef<HTMLButtonElement>(null)
  const tzSelect = useRef<HTMLSelectElement>(null)
  const browserOffset = getBrowserTzOffsetMinutes()
  const validation = validateQuietHours(enabled, windows)
  const tzOptions = QUIET_TZ_OPTIONS.some((option) => option.value === tzOffsetMinutes) ? QUIET_TZ_OPTIONS
    : [...QUIET_TZ_OPTIONS, { value: tzOffsetMinutes, label: formatUtcOffset(tzOffsetMinutes) }].sort((a, b) => a.value - b.value)

  function addWindow(window = pickNextQuietWindow(windows), focus = true) {
    if (disabled || windows.length >= MAX_QUIET_HOURS_WINDOWS) return
    onChange({ enabled: windows.length === 0 ? true : enabled, windows: [...windows, { ...window }],
      tzOffsetMinutes: windows.length === 0 ? browserOffset : tzOffsetMinutes })
    if (focus) requestAnimationFrame(() => startInputs.current[windows.length]?.focus())
  }

  function removeWindow(index: number) {
    if (disabled) return
    const nextWindows = windows.filter((_, windowIndex) => windowIndex !== index)
    onChange({ enabled: nextWindows.length > 0 && enabled, windows: nextWindows, tzOffsetMinutes })
    requestAnimationFrame(() => {
      if (nextWindows.length) startInputs.current[Math.min(index, nextWindows.length - 1)]?.focus()
      else emptyButton.current?.focus()
    })
  }

  function updateWindow(index: number, field: 'start' | 'end', value: string) {
    onChange({ enabled, tzOffsetMinutes, windows: windows.map((window, windowIndex) => windowIndex === index ? { ...window, [field]: value } : window) })
  }

  return <div className="quiet-hours-section stack" role="group" aria-labelledby={headingId} aria-describedby={hintId}
    data-sync-enabled={String(syncEnabled)} data-quiet-enabled={String(enabled)}>
    <div className="quiet-hours-head">
      <span className="quiet-hours-title" id={headingId}><Moon size={14} aria-hidden="true" />闲时休眠
        {windows.length > 0 && <span className="quiet-hours-count">{windows.length}/{MAX_QUIET_HOURS_WINDOWS}</span>}
      </span>
      {windows.length > 0 && <div className="row wrap">
        <label className="row fit quiet-hours-toggle"><input className="switch" type="checkbox" role="switch"
          aria-label="启用闲时休眠" checked={enabled} disabled={disabled}
          onChange={(event) => onChange({ enabled: event.target.checked, windows, tzOffsetMinutes })} />{enabled ? '已开启' : '已暂停'}</label>
        <button type="button" className="button small" disabled={disabled || windows.length >= MAX_QUIET_HOURS_WINDOWS}
          title={windows.length >= MAX_QUIET_HOURS_WINDOWS ? '最多配置 3 个休眠时段' : undefined}
          onClick={() => addWindow()}><Plus size={14} aria-hidden="true" />{windows.length >= MAX_QUIET_HOURS_WINDOWS ? '已达上限' : '添加时段'}</button>
      </div>}
    </div>
    {windows.length === 0 ? <div className="quiet-hours-empty">
      <p>尚未设置休眠时段，定时同步将全天按周期执行。</p>
      <div className="row wrap">
        <button ref={emptyButton} type="button" className="button small" disabled={disabled}
          onClick={() => addWindow(DEFAULT_RECOMMENDED_WINDOW)}>添加推荐 01:00–08:00</button>
        <button type="button" className="button small flat" disabled={disabled}
          onClick={() => addWindow({ start: '00:00', end: '07:00' }, true)}>自定义时段</button>
      </div>
    </div> : <>
      <ol className="quiet-hours-list">{windows.map((window, index) => {
        const rowError = validation.rowErrors[index]
        const rowErrorId = `${id}-error-${index}`
        const duration = windowDurationMinutes(window)
        return <li className="quiet-hours-item" key={index} data-invalid={rowError ? 'true' : undefined}>
          <div className="quiet-hours-row">
            <div className="quiet-hours-range">
              <input type="time" step={60} className="quiet-time-input mono" value={window.start} disabled={disabled}
                ref={(input) => { startInputs.current[index] = input }} aria-label={`第 ${index + 1} 条休眠时段开始时间`}
                aria-invalid={Boolean(rowError)} aria-describedby={rowError ? rowErrorId : undefined}
                onChange={(event) => updateWindow(index, 'start', event.target.value)} />
              <span className="quiet-hours-sep" aria-hidden="true">至</span>
              <input type="time" step={60} className="quiet-time-input mono" value={window.end} disabled={disabled}
                aria-label={`第 ${index + 1} 条休眠时段结束时间`} aria-invalid={Boolean(rowError)}
                aria-describedby={rowError ? rowErrorId : undefined}
                onChange={(event) => updateWindow(index, 'end', event.target.value)} />
            </div>
            <div className="quiet-hours-meta">
              {isOvernightWindow(window) && <span className="pill tone-neutral quiet-overnight-tag" title="跨午夜时段：覆盖当日开始时间至次日结束时间">次日</span>}
              {duration !== null && <span className="quiet-hours-duration">{formatWindowDuration(duration)}</span>}
            </div>
            <button type="button" className="button small quiet-hours-remove" disabled={disabled}
              aria-label={`删除第 ${index + 1} 条休眠时段`} title="删除此时段" onClick={() => removeWindow(index)}><Trash2 size={14} aria-hidden="true" /></button>
          </div>
          {rowError && <small id={rowErrorId} className="quiet-hours-error" role="alert">{rowError}</small>}
        </li>
      })}</ol>
      {!enabled && <small className="muted">闲时休眠已临时暂停，已保留上述时段；重新开启后按原设置生效。</small>}
      <div className="quiet-hours-tz">
        <Globe size={13} aria-hidden="true" /><label className="quiet-hours-tz-label" htmlFor={tzId}>生效时区</label>
        <select ref={tzSelect} id={tzId} className="quiet-tz-select mono" value={tzOffsetMinutes} disabled={disabled}
          onChange={(event) => onChange({ enabled, windows, tzOffsetMinutes: Number(event.target.value) })}>
          {tzOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        {tzOffsetMinutes !== browserOffset && <>
          <span className="pill tone-neutral quiet-tz-diff">当前浏览器为 {formatUtcOffset(browserOffset)}</span>
          <button type="button" className="text-button quiet-tz-sync" disabled={disabled}
            onClick={() => {
              onChange({ enabled, windows, tzOffsetMinutes: browserOffset })
              requestAnimationFrame(() => tzSelect.current?.focus())
            }}>改为当前时区</button>
        </>}
      </div>
      {!syncEnabled && enabled && <small className="muted">定时列表同步已关闭；当前休眠时段仅对自动下载重试生效，开启定时同步后将同时作用于定时扫描。</small>}
    </>}
    {validation.globalError && <p className="notice tone-danger" role="alert">{validation.globalError}</p>}
    {!validation.hasBlockingError && validation.hasOverlap && <p className="notice tone-neutral">部分休眠时段存在重叠，系统将自动合并生效（共约 {formatWindowDuration(validation.mergedMinutes)} / 天）。</p>}
    <small id={hintId} className="quiet-hours-hint">休眠期间仅暂停定时同步与自动下载重试；手动触发同步与单链入库不受影响。</small>
  </div>
}

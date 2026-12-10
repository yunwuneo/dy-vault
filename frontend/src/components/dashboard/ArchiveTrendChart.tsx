import { useId, useState } from 'react'
import type { DashboardResponse, DashboardTrendPoint } from '../../api/types'
import { formatCompact, formatNumber } from '../../utils/format'

const windows = [14, 30] as const
const width = 620
const height = 158

function smoothLine(points: { x: number; y: number }[]) {
  const [first] = points
  if (!first) return ''
  const segments = points.slice(1).map((end, index) => ({ start: points[index]!, end }))
  const slopes = segments.map(({ start, end }) => (end.y - start.y) / (end.x - start.x))
  // The harmonic mean joins consecutive slopes without overshooting the daily counts.
  const tangent = (index: number) => {
    const before = slopes[index - 1] ?? 0
    const after = slopes[index] ?? 0
    return before * after > 0 ? 2 * before * after / (before + after) : 0
  }
  return segments.reduce((path, { start, end }, index) => {
    const step = (end.x - start.x) / 3
    return `${path} C ${start.x + step} ${start.y + step * tangent(index)}, ${end.x - step} ${end.y - step * tangent(index + 1)}, ${end.x} ${end.y}`
  }, `M ${first.x} ${first.y}`)
}

const shortDay = (date: string) => date.slice(5).replace('-', '/')

function TrendPlot({ points }: { points: DashboardTrendPoint[] }) {
  const gradientId = useId()
  const [hovered, setHovered] = useState<number>()
  const [focused, setFocused] = useState<number>()
  const [tabStop, setTabStop] = useState(points.length - 1)
  const max = Math.max(0, ...points.map(({ archived, discovered }) => Math.max(archived, discovered)))
  if (!max) return <div className="dashboard-trend-empty muted">这段时间还没有发现或归档作品。</div>

  const targetInterval = Math.max(1, max / 4)
  const magnitude = 10 ** Math.floor(Math.log10(targetInterval))
  const multiple = targetInterval / magnitude
  const interval = magnitude * (multiple <= 1 ? 1 : multiple <= 2 ? 2 : multiple <= 5 ? 5 : 10)
  const intervals = Math.max(2, Math.ceil(max / interval))
  const yTicks = Array.from({ length: intervals + 1 }, (_, index) => index * interval)
  const axisMax = (intervals + .2) * interval
  const scaleY = (value: number) => height * (1 - value / axisMax)
  const column = width / points.length
  const scaleX = (index: number) => column * (index + .5)
  const xp = (index: number) => `${scaleX(index) / width * 100}%`
  const yp = (value: number) => `${scaleY(value) / height * 100}%`
  const plot = points.map(({ archived }, index) => ({ x: scaleX(index), y: scaleY(archived) }))
  const line = smoothLine(plot)
  const area = `${line} L ${scaleX(points.length - 1)} ${height} L ${scaleX(0)} ${height} Z`
  const tickCount = Math.min(points.length, points.length >= 20 ? 5 : 4)
  const ticks = Array.from({ length: tickCount }, (_, index) => Math.round(index * (points.length - 1) / Math.max(1, tickCount - 1)))
  const activeIndex = hovered ?? focused
  const active = activeIndex === undefined ? undefined : points[activeIndex]

  return <div className="dashboard-chart">
    <div className="dashboard-chart-plot">
      <div className="dashboard-chart-y" aria-hidden="true">{yTicks.map((value) =>
        <span key={value} style={{ top: yp(value) }}>{formatCompact(value)}</span>)}</div>
      <div className="dashboard-chart-bars" aria-hidden="true">
        {points.map(({ date, discovered }, index) => discovered > 0 && <span className="dashboard-chart-bar" key={date}
          style={{ left: xp(index), width: `${48 / points.length}%`, height: `${discovered / axisMax * 100}%` }} />)}
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id={gradientId} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--chart-video)" stopOpacity=".25" />
            <stop offset="100%" stopColor="var(--chart-video)" stopOpacity=".02" />
          </linearGradient>
        </defs>
        {yTicks.map((value) => <line key={value} className="dashboard-chart-rule" data-baseline={value === 0}
          x1="0" x2={width} y1={scaleY(value)} y2={scaleY(value)} vectorEffect="non-scaling-stroke" />)}
        <path d={area} fill={`url(#${gradientId})`} />
        <path className="dashboard-chart-line" d={line} vectorEffect="non-scaling-stroke" />
      </svg>
      {active && activeIndex !== undefined && <>
        <span className="dashboard-chart-cursor" style={{ left: xp(activeIndex) }} aria-hidden="true" />
        <span className="dashboard-chart-point" style={{ left: xp(activeIndex), top: yp(active.archived) }} aria-hidden="true" />
        <div className="dashboard-chart-tooltip glass-elevated" data-flipped={activeIndex >= points.length / 2}
          style={{ left: xp(activeIndex) }} aria-hidden="true">
          <strong>{shortDay(active.date)}</strong>
          <span>已归档 <b>{formatNumber(active.archived)}</b></span>
          <span>新发现 <b>{formatNumber(active.discovered)}</b></span>
        </div>
      </>}
      <div className="dashboard-chart-targets" onMouseLeave={() => setHovered(undefined)} onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(undefined)
      }}>
        {points.map(({ date, archived, discovered }, index) => <button type="button" key={date}
          tabIndex={tabStop === index ? 0 : -1}
          aria-label={`${date}，已归档 ${formatNumber(archived)} 件，新发现 ${formatNumber(discovered)} 件`}
          onMouseEnter={() => setHovered(index)} onFocus={() => { setHovered(undefined); setFocused(index); setTabStop(index) }}
          onKeyDown={(event) => {
            const target = event.key === 'ArrowLeft' ? index - 1 : event.key === 'ArrowRight' ? index + 1
              : event.key === 'Home' ? 0 : event.key === 'End' ? points.length - 1 : null
            if (target === null) return
            event.preventDefault()
            setHovered(undefined)
            const next = Math.max(0, Math.min(points.length - 1, target))
            const buttons = event.currentTarget.parentElement?.querySelectorAll('button')
            buttons?.[next]?.focus()
          }} />)}
      </div>
      <div className="dashboard-chart-x" aria-hidden="true">
        {ticks.map((index) => <span key={index} style={{ left: xp(index) }}>{shortDay(points[index]!.date)}</span>)}
      </div>
    </div>
  </div>
}

export function ArchiveTrendChart({ trend, days, onDaysChange, loading }: {
  trend: DashboardResponse['trend']; days: 14 | 30; onDaysChange: (days: 14 | 30) => void; loading: boolean
}) {
  return <section className="panel dashboard-card dashboard-wide" aria-labelledby="archive-trend-title">
    <header className="dashboard-card-head">
      <h2 id="archive-trend-title">归档趋势</h2>
      <div className="segmented fit" role="group" aria-label="趋势时间范围">
        {windows.map((window) => <button key={window} type="button" className={days === window ? 'selected' : ''}
          aria-pressed={days === window} onClick={() => onDaysChange(window)}>{window} 天</button>)}
      </div>
    </header>
    <div className="dashboard-trend-content" role="group" aria-label={`最近 ${trend.days} 天`} aria-busy={loading}>
      <div className="dashboard-chart-legend">
        <span><i className="dashboard-chart-swatch" />已归档</span>
        <span><i className="dashboard-chart-swatch discovered" />新发现</span>
      </div>
      <TrendPlot key={trend.days} points={trend.points} />
    </div>
  </section>
}

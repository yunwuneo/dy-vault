import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { CodecBucket, DashboardStorage, StorageHealth, WorkType } from '../../api/types'
import { formatBytes, formatNumber } from '../../utils/format'
import { storageHealthLabels, workLabels } from '../../utils/labels'
import { StoragePath } from '../StoragePath'
import { Pill } from '../ui'

const workTypes = Object.keys(workLabels) as WorkType[]
const codecNames: Record<CodecBucket, string> = { h264: 'H.264', hevc: 'HEVC', other: '其他', unknown: '未知' }
const codecTypes = Object.keys(codecNames) as CodecBucket[]
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 })

export function StorageCard({ storage, codecs, minFreeMb, location, migration }: {
  storage: DashboardStorage; codecs: Record<CodecBucket, number>; minFreeMb?: number
  location?: { path: string; external: boolean; health: StorageHealth }
  migration?: { percent: number | null; label?: string; stopping?: boolean }
}) {
  const [highlight, setHighlight] = useState<WorkType>()
  const { total_size_bytes, by_work_type, library_total_bytes, library_used_bytes, library_free_bytes } = storage
  const typeTotal = workTypes.reduce((sum, type) => sum + by_work_type[type], 0)
  const allocation = library_total_bytes !== null && library_total_bytes > 0 && library_used_bytes !== null && library_free_bytes !== null
    ? { total: library_total_bytes, used: library_used_bytes, free: library_free_bytes } : null
  const lowSpace = allocation !== null && minFreeMb !== undefined && allocation.free < minFreeMb * 1024 ** 2
  const codecSummary = codecTypes.filter((type) => codecs[type] > 0).map((type) => `${codecNames[type]} ${formatNumber(codecs[type])}`)
  const health = location?.health ?? storage.storage_status
  const unavailable = health === 'offline' || health === 'read_only'
  const healthTone = health === 'read_only' ? 'warn' : 'danger'

  return <section className="panel dashboard-card dashboard-narrow" aria-labelledby="storage-title">
    <header className="dashboard-card-head">
      <h2 id="storage-title">存储空间</h2><strong className="dashboard-storage-total">{formatBytes(total_size_bytes)}</strong>
    </header>
    {(location || migration || unavailable) && <div className="dashboard-storage-location">
      {location && <StoragePath path={location.path} compact external={location.external} />}
      {location?.external && <Pill tone="progress">外部存储</Pill>}
      {unavailable && <Link className={`pill tone-${healthTone}`} to="/settings#storage">{storageHealthLabels[health]}</Link>}
      {migration && <Link className={`pill tone-${migration.stopping ? 'warn' : 'progress'} tabular-nums`} to="/settings#storage">
        <i className={`status-dot${migration.stopping ? '' : ' pulse'}`} aria-hidden="true" />{migration.label ?? '迁移中'}
        {migration.percent != null && ` ${migration.percent}%`}
      </Link>}
    </div>}
    <div className="dashboard-storage-composition">
      <div className="dashboard-segments dashboard-storage-segments" aria-hidden="true" onMouseLeave={() => setHighlight(undefined)}>
        {workTypes.map((type) => by_work_type[type] > 0 && <span key={type} data-work-type={type}
          data-muted={highlight !== undefined && highlight !== type} style={{ flexGrow: by_work_type[type] }}
          onMouseEnter={() => setHighlight(type)} />)}
      </div>
      <ul className="dashboard-storage-legend">
        {workTypes.map((type) => {
          const size = by_work_type[type]
          if (type === 'unknown' && size === 0) return null
          const label = type === 'unknown' ? '其他' : workLabels[type]
          const share = percent.format(typeTotal ? size / typeTotal : 0)
          return <li key={type} data-work-type={type} data-highlight={highlight === type} tabIndex={size > 0 ? 0 : undefined}
            onMouseEnter={size > 0 ? () => setHighlight(type) : undefined}
            onMouseLeave={size > 0 ? () => setHighlight(undefined) : undefined}
            onFocus={size > 0 ? () => setHighlight(type) : undefined}
            onBlur={size > 0 ? () => setHighlight(undefined) : undefined}>
            <i className="dashboard-chart-swatch" aria-hidden="true" /><span>{label}</span>
            <strong>{formatBytes(size)}</strong><small className="dashboard-storage-share">{share}</small>
          </li>
        })}
      </ul>
      {codecSummary.length > 0 && <p className="dashboard-codecs muted">编码 · {codecSummary.join(' · ')}</p>}
    </div>
    {unavailable ? <div className={`dashboard-volume dashboard-card-section tone-${healthTone}`}>
      <Link className="dashboard-more fit" to="/settings#storage">{health === 'read_only' ? '媒体库为只读' : '媒体库不可访问'} · 前往排查</Link>
    </div> : allocation && <div className={`dashboard-volume dashboard-card-section tone-${lowSpace ? 'warn' : 'progress'}`}>
      <div className="dashboard-volume-track" role="meter" aria-label="媒体库卷已用空间"
        aria-valuemin={0} aria-valuemax={allocation.total} aria-valuenow={Math.min(allocation.total, allocation.used)}
        aria-valuetext={`已用 ${formatBytes(allocation.used)}，共 ${formatBytes(allocation.total)}`}>
        <span style={{ width: `${Math.min(100, allocation.used / allocation.total * 100)}%` }} />
      </div>
      <div className="spread wrap">
        <span>媒体库卷可用 {formatBytes(allocation.free)} / 共 {formatBytes(allocation.total)}</span>
        {lowSpace && <Link className="dashboard-more" to="/settings#storage">存储设置</Link>}
      </div>
    </div>}
  </section>
}

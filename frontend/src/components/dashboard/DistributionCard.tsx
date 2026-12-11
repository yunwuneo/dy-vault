import { Link } from 'react-router-dom'
import type { SourceBucket, WorkType } from '../../api/types'
import { formatNumber } from '../../utils/format'
import { sourceLabels, workLabels } from '../../utils/labels'

const sourceNames: Record<SourceBucket, string> = { ...sourceLabels, collection: '收藏夹' }
const sourceTypes: SourceBucket[] = ['like', 'bookmark', 'collection', 'creator', 'manual_url', 'local_import']
const workTypes = Object.keys(workLabels) as WorkType[]

export function DistributionCard({ sources, workTypes: counts, accountId, scoped }: {
  sources: Record<SourceBucket, number>; workTypes: Record<WorkType, number>; accountId?: number; scoped: (path: string) => string
}) {
  const largestSource = Math.max(1, ...Object.values(sources))
  return <section className="panel dashboard-card dashboard-narrow" aria-labelledby="dashboard-source-title">
    <header className="dashboard-card-head"><h2 id="dashboard-source-title">来源分布</h2></header>
    <ul className="dashboard-sources">
      {sourceTypes.map((source) => {
        const local = source === 'local_import'
        const count = sources[source]
        const to = source === 'collection' ? scoped('/collections') : local ? '/?source=local_import' : scoped(`/?source=${source}`)
        return <li key={source}><Link to={to}>
          <span>{sourceNames[source]}</span>
          <span className="dashboard-source-track" aria-hidden="true">{count > 0 && <i style={{ width: `${count / largestSource * 100}%` }} />}</span>
          {local && accountId !== undefined ? <small>跨账号</small> : <strong>{formatNumber(count)}</strong>}
        </Link></li>
      })}
    </ul>
    <div className="dashboard-card-section dashboard-type-section">
      <h3>作品类型</h3>
      <div className="dashboard-segments dashboard-type-segments" aria-hidden="true">
        {workTypes.map((type) => counts[type] > 0 && <span key={type} data-work-type={type} style={{ flexGrow: counts[type] }} />)}
      </div>
      <div className="dashboard-type-links">
        {workTypes.filter((type) => type !== 'unknown' || counts.unknown > 0).map((type) =>
          <Link key={type} data-work-type={type} to={scoped(`/?work_type=${type}`)}>
            <i className="dashboard-chart-swatch" aria-hidden="true" />{type === 'unknown' ? '其他' : workLabels[type]} <strong>{formatNumber(counts[type])}</strong>
          </Link>)}
      </div>
    </div>
  </section>
}

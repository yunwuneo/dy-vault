import { Archive, CircleDot, Images, ShieldCheck } from 'lucide-react'
import { memo } from 'react'
import { Link } from 'react-router-dom'
import type { WorkSummary } from '../../api/types'
import { formatDuration } from '../../utils/format'
import { archiveLabels, formatCodecLabel, statusTone } from '../../utils/labels'
import { Avatar, MediaImage, Placeholder, Time, WorkProgress } from '../ui'

export const WorkCard = memo(function WorkCard({ work, href, overlay }: {
  work: WorkSummary; href: string; overlay: boolean
}) {
  const cover = work.cover_thumb_url ?? work.cover_origin_url
  const coverFallback = work.cover_origin_url === cover ? null : work.cover_origin_url
  const wide = Boolean(work.primary_width && work.primary_height && work.primary_width / work.primary_height > 1.25)
  const preserved = work.availability !== 'active' && ['archived', 'partial'].includes(work.archive_status)
  const stub = work.availability !== 'active' && (work.is_stub || work.archive_status === 'metadata_only')
  const codec = formatCodecLabel(work.primary_codec, work.is_h265, true)
  const state = ['pending', 'downloading', 'failed', 'partial'].includes(work.archive_status)
  const title = work.desc_text || (work.is_stub ? '上游已失效（无正文快照）' : '无文案作品')
  const duration = formatDuration(work.duration_ms)
  return <Link className="work-card" to={href} state={overlay ? { workOverlay: true } : undefined} preventScrollReset>
    <div className={`work-cover ${wide ? 'cover-wide' : ''}`}>
      {wide && <MediaImage url={cover} className="cover-blur" fallback={
        <MediaImage url={coverFallback} className="cover-blur" />
      } />}
      <MediaImage url={cover} className="cover-image" fallback={
        <MediaImage url={coverFallback} className="cover-image"
          fallback={<Placeholder text={state ? '封面等待下载' : '暂无封面快照'} />} />
      } />
      {preserved ? <span className="cover-pill cover-top-left cover-preserved"><ShieldCheck size={12} />
        <span className="preserved-long">已失效·已留存</span><span className="preserved-short">已留存</span>
      </span> : stub && <span className="cover-pill cover-top-left cover-stub" title="仅元数据存根"><Archive size={12} />仅元数据</span>}
      {state ? <span className={`cover-pill cover-top-right status-${statusTone(work.archive_status)}`}>
        <i className={work.archive_status === 'downloading' ? 'status-dot pulse' : 'status-dot'} />
        {work.archive_status === 'partial' ? '部分' : archiveLabels[work.archive_status]}
      </span> : codec && codec !== 'H264' && codec !== 'H.264' &&
        <span className="cover-pill cover-top-right cover-codec mono">{codec}</span>}
      {(duration || work.work_type.endsWith('_album')) && <div className="cover-bottom" aria-hidden="true">
        <span className="cover-pill">
          {work.work_type === 'live_album' ? <><CircleDot size={12} />实况 · {work.image_count}</>
            : work.work_type === 'image_album' ? <><Images size={12} />{work.image_count}</> : duration}
        </span>
      </div>}
      {(work.archive_status === 'downloading' || work.archive_status === 'pending') && <WorkProgress id={work.id} compact />}
    </div>
    <div className="work-caption">
      <div className="work-title">{title}</div>
      <div className="work-meta"><span><Avatar url={work.author_avatar_url} name={work.author_nickname} />
        <span className="truncate">{work.author_nickname || '未知作者'}</span></span>
        <Time value={work.published_at ?? work.first_seen_at} mode="short" />
      </div>
    </div>
  </Link>
})

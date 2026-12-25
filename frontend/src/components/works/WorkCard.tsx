import { AlertCircle, Archive, CircleDot, Images, Loader2, ShieldCheck } from 'lucide-react'
import { memo } from 'react'
import { Link } from 'react-router-dom'
import type { MouseEvent, ReactNode } from 'react'
import type { WorkSummary } from '../../api/types'
import { formatDuration } from '../../utils/format'
import { MediaImage, Placeholder, WorkProgress } from '../ui'

export const WorkCard = memo(function WorkCard({
  work,
  href,
  overlay,
  onOpen,
}: {
  work: WorkSummary
  href: string
  overlay?: boolean
  onOpen?: (work: WorkSummary) => void
}) {
  const cover = work.cover_thumb_url ?? work.cover_origin_url
  const coverFallback = work.cover_origin_url === cover ? null : work.cover_origin_url
  const preserved = work.availability !== 'active' && ['archived', 'partial'].includes(work.archive_status)
  const stub = work.is_stub || work.archive_status === 'metadata_only'
  const status = work.archive_status
  const duration = formatDuration(work.duration_ms)
  const label = work.desc_text || (work.is_stub ? '上游已失效（无正文快照）' : work.author_nickname || '无文案作品')

  // Strictly at most 1 minimalist bottom-left indicator
  let meta: { icon?: ReactNode; text: string; tone?: string } | null = null
  if (status === 'failed') {
    meta = { icon: <AlertCircle size={12} />, text: '失败', tone: 'danger' }
  } else if (status === 'downloading') {
    meta = { icon: <Loader2 size={12} />, text: '下载中', tone: 'progress' }
  } else if (status === 'pending') {
    meta = { text: '排队', tone: 'neutral' }
  } else if (status === 'partial') {
    meta = { text: '部分', tone: 'warn' }
  } else if (stub) {
    meta = { icon: <Archive size={12} />, text: '存根', tone: 'neutral' }
  } else if (preserved) {
    meta = { icon: <ShieldCheck size={12} />, text: '留存', tone: 'preserved' }
  } else if (work.work_type === 'live_album') {
    meta = { icon: <CircleDot size={12} />, text: String(work.image_count || 1) }
  } else if (work.work_type === 'image_album') {
    meta = { icon: <Images size={12} />, text: String(work.image_count || 1) }
  } else if (duration) {
    meta = { text: duration }
  }

  function handleClick(event: MouseEvent<HTMLAnchorElement>) {
    if (!onOpen || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return
    }
    event.preventDefault()
    onOpen(work)
  }

  return (
    <Link
      className="work-card"
      to={href}
      state={overlay ? { workOverlay: true } : undefined}
      onClick={handleClick}
      aria-label={label}
      preventScrollReset
    >
      <div className="work-cover">
        <MediaImage
          url={cover}
          className="cover-image"
          fallback={
            <MediaImage
              url={coverFallback}
              className="cover-image"
              fallback={<Placeholder text={status === 'pending' || status === 'downloading' ? '待下载' : undefined} />}
            />
          }
        />
        {meta && (
          <span className={`work-tile-meta${meta.tone ? ` tone-${meta.tone}` : ''}`} aria-hidden="true">
            {meta.icon}
            <span>{meta.text}</span>
          </span>
        )}
        {(status === 'downloading' || status === 'pending') && <WorkProgress id={work.id} compact />}
      </div>
    </Link>
  )
})

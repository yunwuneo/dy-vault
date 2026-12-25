import { useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import { formatDuration } from '../../utils/format'

export function FeedSeekBar({
  currentTime,
  duration,
  onSeek,
  onScrubChange,
}: {
  currentTime: number
  duration: number
  onSeek: (time: number) => void
  onScrubChange?: (dragging: boolean) => void
}) {
  const trackRef = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState(false)
  const [scrubRatio, setScrubRatio] = useState<number | null>(null)

  if (!Number.isFinite(duration) || duration <= 0) return null

  const ratio = scrubRatio ?? Math.min(1, Math.max(0, currentTime / duration))
  const displayTime = ratio * duration

  function computeRatio(clientX: number) {
    const rect = trackRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return 0
    return Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
  }

  function start(event: ReactPointerEvent<HTMLDivElement>) {
    event.stopPropagation()
    const next = computeRatio(event.clientX)
    setDragging(true)
    setScrubRatio(next)
    onScrubChange?.(true)
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function move(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragging) return
    event.stopPropagation()
    const next = computeRatio(event.clientX)
    setScrubRatio(next)
  }

  function end(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragging) return
    event.stopPropagation()
    const next = computeRatio(event.clientX)
    setDragging(false)
    setScrubRatio(null)
    onScrubChange?.(false)
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
    onSeek(next * duration)
  }

  return (
    <div
      className="feed-seek-wrap"
      data-dragging={dragging ? 'true' : undefined}
      role="slider"
      aria-label="播放进度"
      aria-valuemin={0}
      aria-valuemax={Math.round(duration)}
      aria-valuenow={Math.round(displayTime)}
      tabIndex={0}
      onClick={(event) => event.stopPropagation()}
      onPointerDown={start}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={(event) => {
        if (event.key === 'ArrowLeft') {
          event.preventDefault()
          event.stopPropagation()
          onSeek(Math.max(0, currentTime - 5))
        } else if (event.key === 'ArrowRight') {
          event.preventDefault()
          event.stopPropagation()
          onSeek(Math.min(duration, currentTime + 5))
        }
      }}
    >
      {dragging && (
        <div className="feed-seek-time">
          {formatDuration(displayTime * 1000) || '00:00'} / {formatDuration(duration * 1000) || '00:00'}
        </div>
      )}
      <div ref={trackRef} className="feed-seek-track">
        <div className="feed-seek-fill" style={{ width: `${ratio * 100}%` }}>
          <span className="feed-seek-thumb" />
        </div>
      </div>
    </div>
  )
}

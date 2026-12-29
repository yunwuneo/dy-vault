import { ChevronLeft, ChevronRight, Download, FileVideo, Play } from 'lucide-react'
import { useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, Ref } from 'react'
import type { AssetView, WorkDetail, WorkSummary } from '../../api/types'
import { formatBitrate, formatBytes } from '../../utils/format'
import { archiveLabels, assetStatusLabels, formatCodecLabel, hevcCodecs, vvcCodecs } from '../../utils/labels'
import { mediaUrl } from '../../utils/safety'
import { WorkProgress } from '../ui'
import { orderedSlides } from '../works/MediaStage'
import { FeedHUD } from './FeedHUD'
import { FeedSeekBar } from './FeedSeekBar'

const vvcMime = ['vvc1.1.L93.CQA', 'vvc1', 'vvi1']
const hevcMime = ['hvc1.1.6.L93.B0', 'hev1.1.6.L93.B0']

let cachedProbeVideo: HTMLVideoElement | null = null
function getProbeVideo() {
  if (!cachedProbeVideo && typeof document !== 'undefined') {
    cachedProbeVideo = document.createElement('video')
  }
  return cachedProbeVideo
}

export function feedDecodePreflight(asset: AssetView) {
  const codec = asset.video_codec?.trim().toLowerCase() ?? ''
  const known: Record<string, string[]> = { av1: ['av01.0.08M.08'], vp9: ['vp09.00.10.08'] }
  const profiles = vvcCodecs.has(codec) ? vvcMime : asset.is_h265 || hevcCodecs.has(codec) ? hevcMime : known[codec]
  const mime = asset.mime_type?.split(';')[0]?.trim() || 'video/mp4'
  if (!profiles) return false
  const video = getProbeVideo()
  if (!video) return false
  return !profiles.some((profile) => video.canPlayType(`${mime}; codecs="${profile}"`))
}

export interface FeedSlideHandle {
  togglePlay: () => void
  toggleBgm: () => void
  stepSlide: (delta: number) => void
  seekTo: (time: number) => void
  pauseMedia: () => void
}

export function FeedSlide({
  work,
  detail,
  liked,
  bookmarked,
  diggCount,
  collectCount,
  interactionPending,
  onToggleLike,
  onToggleBookmark,
  active,
  near,
  muted,
  playbackRate,
  objectFit,
  autoAdvance,
  clearScreen,
  onExitClearScreen,
  onToggleMute,
  onOpenAuthor,
  onOpenDetails,
  onOpenMore,
  onVideoEnded,
  onEdgeSwipeBack,
  onSlideIndexChange,
  isOverlay,
  handleRef,
}: {
  work: WorkSummary
  detail?: WorkDetail
  liked: boolean
  bookmarked: boolean
  diggCount?: number | null
  collectCount?: number | null
  interactionPending?: boolean
  onToggleLike: () => void
  onToggleBookmark: () => void
  active: boolean
  near: boolean
  muted: boolean
  playbackRate: number
  objectFit: 'contain' | 'cover'
  autoAdvance: boolean
  clearScreen: boolean
  onExitClearScreen: () => void
  onToggleMute: () => void
  onOpenAuthor: () => void
  onOpenDetails: () => void
  onOpenMore: () => void
  onVideoEnded?: () => void
  onEdgeSwipeBack?: () => void
  onSlideIndexChange?: (index: number) => void
  isOverlay?: boolean
  handleRef?: Ref<FeedSlideHandle>
}) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const audioRef = useRef<HTMLAudioElement>(null)
  const [paused, setPaused] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [preflightOverride, setPreflightOverride] = useState(false)
  const [videoFailed, setVideoFailed] = useState(false)
  const [slideIndex, setSlideIndex] = useState(0)
  const [livePlaying, setLivePlaying] = useState(false)
  const [bgmPlaying, setBgmPlaying] = useState(false)
  const [scrubbing, setScrubbing] = useState(false)

  const swipeStart = useRef<{ x: number; y: number } | null>(null)
  const swipedRef = useRef(false)

  const assets = detail?.media_assets
  const slides = useMemo(() => orderedSlides(detail), [detail])
  const isAlbum = slides.length > 0 || work.work_type === 'image_album' || work.work_type === 'live_album'
  const safeSlideIndex = Math.min(slideIndex, Math.max(0, slides.length - 1))
  const currentSlide = slides[safeSlideIndex]
  const liveMap = useMemo(
    () => new Map((assets ?? []).filter((item) => item.role === 'live_photo_video').map((item) => [item.sort_order, item])),
    [assets]
  )
  const currentLive = currentSlide ? liveMap.get(currentSlide.sort_order) : undefined
  const bgm = useMemo(
    () => (assets ?? []).find((item) => item.role === 'audio_bgm' && item.status === 'ready'),
    [assets]
  )
  const primary = useMemo(
    () => (assets ?? []).find((item) => item.role === 'video_primary'),
    [assets]
  )
  const cover = mediaUrl(work.cover_origin_url) ?? mediaUrl(work.cover_thumb_url)
  const videoUrl = primary?.status === 'ready' ? mediaUrl(primary.stream_url) : undefined
  const isVideo = Boolean(!isAlbum && videoUrl)
  const primaryPreflight = useMemo(
    () => (primary ? feedDecodePreflight(primary) : false),
    [primary]
  )
  const needsPreflight = Boolean(primary && !preflightOverride && primaryPreflight)

  const mutedRef = useRef(muted)
  const rateRef = useRef(playbackRate)
  const bgmId = bgm?.id

  useEffect(() => {
    mutedRef.current = muted
    rateRef.current = playbackRate
    const video = videoRef.current
    if (video) {
      video.muted = muted
      video.playbackRate = playbackRate
    }
    const audio = audioRef.current
    if (audio) {
      audio.muted = muted
    }
  }, [muted, playbackRate, videoUrl, bgmId, active])

  // Pause media when tab goes to background
  useEffect(() => {
    if (!active) return
    const onVisibility = () => {
      if (document.hidden) {
        videoRef.current?.pause()
        audioRef.current?.pause()
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [active])

  useEffect(() => {
    const video = videoRef.current
    const audio = audioRef.current
    if (!active) {
      if (video && !video.paused) video.pause()
      if (audio && !audio.paused) audio.pause()
      return
    }
    if (isVideo && video && !needsPreflight && !videoFailed) {
      video.muted = mutedRef.current
      video.playbackRate = rateRef.current
      const p = video.play()
      if (p) {
        p.then(() => setPaused(false)).catch(() => {
          setPaused(true)
        })
      }
    }
    if (isAlbum && bgmId && audio) {
      audio.muted = mutedRef.current
      const p = audio.play()
      if (p) p.then(() => setBgmPlaying(true)).catch(() => setBgmPlaying(false))
    }
  }, [active, isVideo, isAlbum, needsPreflight, videoFailed, videoUrl, bgmId])

  const selectSlideIndex = (next: number) => {
    const clamped = Math.min(slides.length - 1, Math.max(0, next))
    if (clamped !== slideIndex) {
      setSlideIndex(clamped)
      setLivePlaying(false)
      onSlideIndexChange?.(clamped)
    }
  }

  const toggleBgm = () => {
    const audio = audioRef.current
    if (!audio) return
    if (audio.paused) {
      if (mutedRef.current) onToggleMute()
      void audio.play().then(() => setBgmPlaying(true)).catch(() => undefined)
    } else if (mutedRef.current) {
      onToggleMute()
    } else {
      audio.pause()
      setBgmPlaying(false)
    }
  }

  const togglePlay = () => {
    if (swipedRef.current) {
      swipedRef.current = false
      return
    }
    if (clearScreen) {
      onExitClearScreen()
      return
    }
    if (isVideo && videoRef.current) {
      if (videoRef.current.paused) {
        void videoRef.current.play().then(() => setPaused(false)).catch(() => undefined)
      } else {
        videoRef.current.pause()
        setPaused(true)
      }
    } else if (isAlbum && audioRef.current) {
      toggleBgm()
    }
  }

  const stepSlide = (delta: number) => {
    if (!slides.length) return
    selectSlideIndex(safeSlideIndex + delta)
  }

  useImperativeHandle(handleRef, () => ({
    togglePlay,
    toggleBgm,
    stepSlide,
    seekTo: (time: number) => {
      if (videoRef.current) {
        videoRef.current.currentTime = time
        setCurrentTime(time)
      }
    },
    pauseMedia: () => {
      videoRef.current?.pause()
      audioRef.current?.pause()
    },
  }))

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || scrubbing) return
    swipedRef.current = false
    swipeStart.current = { x: event.clientX, y: event.clientY }
  }

  function onPointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const start = swipeStart.current
    swipeStart.current = null
    if (!start || scrubbing) return
    const dx = event.clientX - start.x
    const dy = event.clientY - start.y
    const absX = Math.abs(dx)
    const absY = Math.abs(dy)

    // Left edge swipe right to return (offset from 0..16px to avoid iOS Safari system edge gesture)
    if (isOverlay && start.x >= 16 && start.x < 44 && dx > 64 && absY < 56) {
      swipedRef.current = true
      onEdgeSwipeBack?.()
      return
    }

    // Horizontal gesture
    if (absX > 52 && absX > absY * 1.4) {
      swipedRef.current = true
      if (isAlbum && slides.length > 1) {
        if (dx < -52) {
          if (safeSlideIndex < slides.length - 1) stepSlide(1)
          else onOpenAuthor()
          return
        }
        if (dx > 52 && safeSlideIndex > 0) {
          stepSlide(-1)
          return
        }
      } else if (dx < -64 && absY < 56) {
        onOpenAuthor()
        return
      }
    }
  }

  const vvc = primary ? vvcCodecs.has(primary.video_codec?.trim().toLowerCase() ?? '') : false
  const primaryDownload = primary ? mediaUrl(primary.download_url) : undefined
  const liveUrl = currentLive?.status === 'ready' ? mediaUrl(currentLive.stream_url) : undefined
  const showLive = Boolean(livePlaying && liveUrl && active)

  return (
    <article
      className="feed-slide"
      aria-label={work.desc_text || work.author_nickname || '作品'}
      onPointerDown={onPointerDown}
      onPointerUp={onPointerUp}
      onPointerCancel={() => { swipeStart.current = null; swipedRef.current = false }}
    >
      {/* Background blur for letterboxing */}
      {cover && <img src={cover} alt="" className="feed-backdrop-blur" aria-hidden="true" referrerPolicy="no-referrer" decoding="async" />}

      {/* Media content */}
      {!near ? (
        cover && <img src={cover} alt="" className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`} referrerPolicy="no-referrer" loading="lazy" decoding="async" />
      ) : isAlbum && currentSlide ? (
        <div className="feed-album-stage">
          {showLive ? (
            <video
              key={`live:${currentLive!.id}`}
              src={liveUrl}
              className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`}
              autoPlay
              loop
              muted={muted || bgmPlaying}
              playsInline
              onError={() => setLivePlaying(false)}
            />
          ) : (
            <img
              key={`slide:${currentSlide.id}`}
              src={mediaUrl(currentSlide.stream_url) ?? cover}
              alt={`图集第 ${safeSlideIndex + 1} 张`}
              className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`}
              referrerPolicy="no-referrer"
              decoding="async"
            />
          )}

          {slides.length > 1 && (
            <>
              <span className="feed-album-count">{safeSlideIndex + 1} / {slides.length}</span>
              <button
                type="button"
                className="feed-album-arrow prev"
                aria-label="上一张"
                disabled={safeSlideIndex <= 0}
                onClick={(e) => { e.stopPropagation(); stepSlide(-1) }}
              >
                <ChevronLeft size={22} />
              </button>
              <button
                type="button"
                className="feed-album-arrow next"
                aria-label="下一张"
                disabled={safeSlideIndex >= slides.length - 1}
                onClick={(e) => { e.stopPropagation(); stepSlide(1) }}
              >
                <ChevronRight size={22} />
              </button>
              <div className="feed-album-dots" aria-label="图集页码">
                {slides.slice(0, 12).map((s, idx) => (
                  <button
                    key={s.id}
                    type="button"
                    className="feed-album-dot"
                    aria-current={idx === safeSlideIndex ? 'true' : undefined}
                    aria-label={`第 ${idx + 1} 张`}
                    onClick={(e) => { e.stopPropagation(); selectSlideIndex(idx) }}
                  />
                ))}
              </div>
            </>
          )}

          {bgm && (
            <audio
              ref={audioRef}
              src={mediaUrl(bgm.stream_url)}
              loop
              muted={muted}
              preload={active ? 'auto' : 'metadata'}
              onPlay={() => setBgmPlaying(true)}
              onPause={() => setBgmPlaying(false)}
            />
          )}
        </div>
      ) : isVideo && primary ? (
        needsPreflight || videoFailed ? (
          <div className="feed-fallback" onClick={(e) => e.stopPropagation()}>
            <FileVideo size={30} />
            <strong>当前浏览器无法直接解码此编码</strong>
            <p>{vvc ? '这是 ByteVC2（VVC / H.266）视频，可下载原文件用 VLC / IINA 播放。' : '原始文件已安全留存本地，可下载后使用系统播放器播放。'}</p>
            <code>{[
              formatCodecLabel(primary.video_codec, primary.is_h265),
              primary.width && primary.height && `${primary.width}×${primary.height}`,
              primary.fps && `${primary.fps} fps`,
              primary.bitrate && formatBitrate(primary.bitrate),
              primary.file_size_bytes != null && formatBytes(primary.file_size_bytes),
            ].filter(Boolean).join(' · ')}</code>
            <div className="row wrap" style={{ justifyContent: 'center' }}>
              {primaryDownload && <a className="button cta small" href={primaryDownload} download><Download size={15} />下载原文件</a>}
              {needsPreflight && !videoFailed && (
                <button type="button" className="button subtle small" onClick={() => setPreflightOverride(true)}>仍尝试播放</button>
              )}
            </div>
          </div>
        ) : (
          <video
            ref={videoRef}
            className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`}
            src={videoUrl}
            poster={cover}
            playsInline
            loop={!autoAdvance}
            muted={muted}
            preload={active ? 'auto' : 'metadata'}
            onTimeUpdate={(e) => { if (!scrubbing) setCurrentTime(e.currentTarget.currentTime) }}
            onLoadedMetadata={(e) => {
              setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)
              if (e.currentTarget.videoWidth === 0 && (primary.width == null || primary.width > 0)) {
                setVideoFailed(true)
              }
            }}
            onPlay={() => setPaused(false)}
            onPause={() => setPaused(true)}
            onEnded={() => { if (autoAdvance) onVideoEnded?.() }}
            onError={(e) => { if (e.currentTarget.error?.code !== 1) setVideoFailed(true) }}
          />
        )
      ) : (
        <>
          {cover && <img src={cover} alt="" className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`} referrerPolicy="no-referrer" decoding="async" />}
          {detail && !primary && (
            <div className="feed-fallback" onClick={(e) => e.stopPropagation()}>
              <FileVideo size={28} />
              <strong>{work.is_stub || work.archive_status === 'metadata_only' ? '仅元数据存根' : archiveLabels[work.archive_status]}</strong>
              {['pending', 'downloading'].includes(work.archive_status) && <WorkProgress id={work.id} />}
            </div>
          )}
          {primary && primary.status !== 'ready' && (
            <div className="feed-fallback" onClick={(e) => e.stopPropagation()}>
              <FileVideo size={28} />
              <strong>{assetStatusLabels[primary.status]}</strong>
              {primary.last_error && <p>{primary.last_error}</p>}
              {['pending', 'downloading'].includes(work.archive_status) && <WorkProgress id={work.id} />}
            </div>
          )}
        </>
      )}

      {/* Tap surface for single-tap play/pause or exit clear screen */}
      <button
        type="button"
        className="feed-tap-surface"
        aria-label={clearScreen ? '退出清屏' : paused ? '播放' : '暂停'}
        onClick={togglePlay}
      />

      {/* Pause indicator glyph */}
      {isVideo && paused && !needsPreflight && !videoFailed && !clearScreen && (
        <div className="feed-pause-glyph" aria-hidden="true">
          <Play size={56} fill="currentColor" strokeWidth={1} />
        </div>
      )}

      {/* HUD */}
      <FeedHUD
        work={work}
        detail={detail}
        liked={liked}
        bookmarked={bookmarked}
        diggCount={diggCount}
        collectCount={collectCount}
        interactionPending={interactionPending}
        onToggleLike={onToggleLike}
        onToggleBookmark={onToggleBookmark}
        isVideo={isVideo}
        muted={muted}
        onToggleMute={onToggleMute}
        hasLiveVideo={Boolean(liveUrl)}
        livePlaying={showLive}
        onToggleLive={() => setLivePlaying((prev) => !prev)}
        hasBgm={Boolean(bgm)}
        bgmPlaying={bgmPlaying}
        onToggleBgm={toggleBgm}
        onOpenAuthor={onOpenAuthor}
        onOpenDetails={onOpenDetails}
        onOpenMore={onOpenMore}
      />

      {/* Ultra-thin seek bar for videos */}
      {isVideo && !needsPreflight && !videoFailed && (
        <FeedSeekBar
          currentTime={currentTime}
          duration={duration}
          onScrubChange={setScrubbing}
          onSeek={(t) => {
            if (videoRef.current) videoRef.current.currentTime = t
            setCurrentTime(t)
          }}
        />
      )}
    </article>
  )
}

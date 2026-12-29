import { ChevronLeft, ChevronRight, Download, FileVideo, Play } from 'lucide-react'
import { useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react'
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
const STATIC_SLIDE_DWELL_MS = 3000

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
  const liveVideoRef = useRef<HTMLVideoElement>(null)
  const audioRef = useRef<HTMLAudioElement>(null)
  const [prevActive, setPrevActive] = useState(active)
  const [paused, setPaused] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [preflightOverride, setPreflightOverride] = useState(false)
  const [videoFailed, setVideoFailed] = useState(false)
  const [slideIndex, setSlideIndex] = useState(0)
  const [slideLocked, setSlideLocked] = useState(false)
  const [liveDisabledSlideId, setLiveDisabledSlideId] = useState<number | null>(null)
  const [liveReplayNonce, setLiveReplayNonce] = useState(0)
  const [failedLiveIds, setFailedLiveIds] = useState<number[]>([])
  const [slideProgress, setSlideProgress] = useState(0)
  const [bgmPlaying, setBgmPlaying] = useState(false)
  const [bgmPausedByUser, setBgmPausedByUser] = useState(false)
  const [bgmFailedId, setBgmFailedId] = useState<number | null>(null)
  const [audioBlocked, setAudioBlocked] = useState(false)
  const [scrubbing, setScrubbing] = useState(false)

  // Reset album & pause state cleanly when leaving this slide so revisiting starts fresh like Douyin.
  if (active !== prevActive) {
    setPrevActive(active)
    if (!active) {
      setPaused(false)
      setSlideIndex(0)
      setSlideLocked(false)
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      setBgmPlaying(false)
      setBgmPausedByUser(false)
      setAudioBlocked(false)
    }
  }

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
  const hasAnyReadyLive = useMemo(
    () => slides.some((slide) => {
      const candidate = liveMap.get(slide.sort_order)
      return Boolean(candidate && candidate.status === 'ready' && mediaUrl(candidate.stream_url))
    }),
    [slides, liveMap]
  )
  const isLiveAlbum = work.work_type === 'live_album' || hasAnyReadyLive
  const currentLive = currentSlide ? liveMap.get(currentSlide.sort_order) : undefined
  const liveUrl = currentLive?.status === 'ready' ? mediaUrl(currentLive.stream_url) : undefined
  const currentLivePreflight = useMemo(
    () => (currentLive ? feedDecodePreflight(currentLive) : false),
    [currentLive]
  )
  const currentLivePlayable = Boolean(
    currentLive && liveUrl && !currentLivePreflight && !failedLiveIds.includes(currentLive.id)
  )

  const bgm = useMemo(
    () => (assets ?? []).find((item) => item.role === 'audio_bgm' && item.status === 'ready'),
    [assets]
  )
  const bgmUrl = bgm ? mediaUrl(bgm.stream_url) : undefined
  const bgmId = bgm?.id
  const hasPlayableBgm = Boolean(bgmUrl && bgmId !== bgmFailedId)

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

  const showLive = Boolean(
    active && isAlbum && isLiveAlbum && currentLivePlayable && liveDisabledSlideId !== currentSlide?.id
  )
  const shouldPlayBgm = Boolean(active && isAlbum && hasPlayableBgm && !paused && !bgmPausedByUser)
  const liveVideoMuted = muted || hasPlayableBgm

  const mutedRef = useRef(muted)
  const rateRef = useRef(playbackRate)
  const activeRef = useRef(active)
  const pausedRef = useRef(paused)
  const shouldPlayBgmRef = useRef(shouldPlayBgm)
  const showLiveRef = useRef(showLive)
  const isVideoRef = useRef(isVideo)

  useEffect(() => {
    mutedRef.current = muted
    rateRef.current = playbackRate
    activeRef.current = active
    pausedRef.current = paused
    shouldPlayBgmRef.current = shouldPlayBgm
    showLiveRef.current = showLive
    isVideoRef.current = isVideo
  }, [muted, playbackRate, active, paused, shouldPlayBgm, showLive, isVideo])

  const startBgmPlayback = useCallback((audio: HTMLAudioElement) => {
    audio.muted = mutedRef.current
    const p = audio.play()
    if (p) {
      p.then(() => {
        setBgmPlaying(true)
        setAudioBlocked(false)
      }).catch((err: unknown) => {
        setBgmPlaying(false)
        if (err instanceof DOMException && err.name === 'NotAllowedError') {
          setAudioBlocked(true)
        }
      })
    }
  }, [])

  // Sync mute & playback rate on main video, live video, and BGM audio
  useEffect(() => {
    const video = videoRef.current
    if (video) {
      video.muted = muted
      video.playbackRate = playbackRate
    }
    const liveVideo = liveVideoRef.current
    if (liveVideo) {
      liveVideo.muted = liveVideoMuted
    }
    const audio = audioRef.current
    if (audio) {
      audio.muted = muted
    }
  }, [muted, playbackRate, videoUrl, bgmUrl, liveVideoMuted, active, showLive, liveReplayNonce])

  // Pause media when tab goes to background and resume when returning
  useEffect(() => {
    if (!active) return
    const onVisibility = () => {
      if (document.hidden) {
        videoRef.current?.pause()
        liveVideoRef.current?.pause()
        audioRef.current?.pause()
      } else if (activeRef.current && !pausedRef.current) {
        if (isVideoRef.current && videoRef.current) {
          void videoRef.current.play().catch(() => undefined)
        }
        if (showLiveRef.current && liveVideoRef.current) {
          void liveVideoRef.current.play().catch(() => undefined)
        }
        if (shouldPlayBgmRef.current && audioRef.current) {
          startBgmPlayback(audioRef.current)
        }
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [active, startBgmPlayback])

  // Control main video playback
  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    if (!active || paused || needsPreflight || videoFailed || !isVideo) {
      if (!video.paused) video.pause()
      return
    }
    video.muted = mutedRef.current
    video.playbackRate = rateRef.current
    const p = video.play()
    if (p) {
      p.then(() => setPaused(false)).catch(() => {
        setPaused(true)
      })
    }
  }, [active, paused, isVideo, needsPreflight, videoFailed, videoUrl])

  // Control continuous album BGM playback (never restarted on slide changes!)
  useEffect(() => {
    const audio = audioRef.current
    if (!audio) return
    if (!active) {
      if (!audio.paused) audio.pause()
      if (audio.currentTime > 0) {
        try { audio.currentTime = 0 } catch { /* ignore seek before metadata */ }
      }
      return
    }
    if (!shouldPlayBgm) {
      if (!audio.paused) audio.pause()
      return
    }
    startBgmPlayback(audio)
  }, [active, shouldPlayBgm, bgmUrl, muted, startBgmPlayback])

  // Control live photo <video> playback (auto-play on slide entry, hold frame on pause)
  useEffect(() => {
    const liveVideo = liveVideoRef.current
    if (!liveVideo) return
    if (!active || !showLive || paused) {
      if (!liveVideo.paused) liveVideo.pause()
      return
    }
    liveVideo.muted = liveVideoMuted
    const p = liveVideo.play()
    if (p) {
      p.catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'NotAllowedError' && !liveVideo.muted) {
          liveVideo.muted = true
          setAudioBlocked(true)
          void liveVideo.play().catch(() => undefined)
        }
      })
    }
  }, [active, showLive, paused, liveUrl, liveReplayNonce, liveVideoMuted])

  // One-shot gesture unlock if browser autoplay policy blocked audio on initial load
  useEffect(() => {
    if (!active || paused || muted || !audioBlocked) return
    const unlock = () => {
      if (shouldPlayBgmRef.current && audioRef.current) {
        startBgmPlayback(audioRef.current)
      } else if (showLiveRef.current && liveVideoRef.current && !hasPlayableBgm) {
        liveVideoRef.current.muted = false
        void liveVideoRef.current.play().then(() => setAudioBlocked(false)).catch(() => undefined)
      }
    }
    window.addEventListener('pointerdown', unlock, { capture: true, once: true })
    window.addEventListener('keydown', unlock, { capture: true, once: true })
    return () => {
      window.removeEventListener('pointerdown', unlock, { capture: true })
      window.removeEventListener('keydown', unlock, { capture: true })
    }
  }, [active, paused, muted, audioBlocked, hasPlayableBgm, startBgmPlayback])

  const advanceAutoSlide = useCallback(() => {
    if (slides.length <= 1) {
      if (autoAdvance) {
        onVideoEnded?.()
        return
      }
      setSlideProgress(0)
      setLiveDisabledSlideId(null)
      setLiveReplayNonce((n) => n + 1)
      return
    }
    if (safeSlideIndex < slides.length - 1) {
      const next = safeSlideIndex + 1
      setSlideIndex(next)
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      onSlideIndexChange?.(next)
    } else if (autoAdvance) {
      onVideoEnded?.()
    } else {
      setSlideIndex(0)
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      onSlideIndexChange?.(0)
    }
  }, [slides.length, safeSlideIndex, autoAdvance, onVideoEnded, onSlideIndexChange])

  // Dwell timer for static slides inside a live_album when auto-playing sequentially
  const runStaticDwell = Boolean(
    active && isAlbum && isLiveAlbum && !paused && !slideLocked && slides.length > 1 && !showLive
  )
  useEffect(() => {
    if (!runStaticDwell) return
    const start = performance.now()
    let rafId = 0
    const tick = (now: number) => {
      const ratio = Math.min(1, (now - start) / STATIC_SLIDE_DWELL_MS)
      setSlideProgress(ratio)
      if (ratio >= 1) {
        advanceAutoSlide()
        return
      }
      rafId = requestAnimationFrame(tick)
    }
    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [runStaticDwell, safeSlideIndex, advanceAutoSlide])

  const selectSlideIndex = (next: number, { manual = true } = {}) => {
    if (!slides.length) return
    const clamped = Math.min(slides.length - 1, Math.max(0, next))
    if (manual) {
      setSlideLocked(true)
    }
    if (clamped !== safeSlideIndex) {
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      setSlideIndex(clamped)
      onSlideIndexChange?.(clamped)
    } else if (manual && isLiveAlbum && currentLivePlayable && !paused && !showLive) {
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      setLiveReplayNonce((n) => n + 1)
    }
  }

  const handleLiveEnded = () => {
    if (paused) return
    if (slideLocked) {
      // Manually stopped on this slide: stay cleanly on this slide without auto-jumping away
      if (currentSlide) setLiveDisabledSlideId(currentSlide.id)
      setSlideProgress(1)
      return
    }
    if (slides.length <= 1) {
      if (autoAdvance) {
        onVideoEnded?.()
        return
      }
      const lv = liveVideoRef.current
      if (lv) {
        lv.currentTime = 0
        setSlideProgress(0)
        void lv.play().catch(() => undefined)
      }
      return
    }
    advanceAutoSlide()
  }

  const toggleLive = () => {
    if (!currentSlide || !currentLivePlayable) return
    if (showLive && !paused) {
      // Stop live animation & hold crisp still photo on current slide
      setSlideLocked(true)
      setLiveDisabledSlideId(currentSlide.id)
      setSlideProgress(1)
    } else {
      // Replay current slide's live photo (preserving manual stop lock if already locked)
      setPaused(false)
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      setLiveReplayNonce((n) => n + 1)
    }
  }

  const resumeAutoSlide = () => {
    setSlideLocked(false)
    setPaused(false)
    setBgmPausedByUser(false)
    if (currentSlide && liveDisabledSlideId === currentSlide.id) {
      setLiveDisabledSlideId(null)
      setSlideProgress(0)
      setLiveReplayNonce((n) => n + 1)
    }
  }

  const unlockAudio = () => {
    if (muted) onToggleMute()
    setBgmPausedByUser(false)
    setAudioBlocked(false)
    if (audioRef.current && hasPlayableBgm) {
      audioRef.current.muted = false
      startBgmPlayback(audioRef.current)
    } else if (liveVideoRef.current && !hasPlayableBgm) {
      liveVideoRef.current.muted = false
      void liveVideoRef.current.play().catch(() => undefined)
    }
  }

  const toggleBgm = () => {
    const audio = audioRef.current
    if (!audio || !hasPlayableBgm) return
    if (mutedRef.current) {
      onToggleMute()
      setBgmPausedByUser(false)
      setAudioBlocked(false)
      audio.muted = false
      if (!paused) startBgmPlayback(audio)
      return
    }
    if (audio.paused || bgmPausedByUser || audioBlocked) {
      setBgmPausedByUser(false)
      setAudioBlocked(false)
      if (paused) setPaused(false)
      startBgmPlayback(audio)
    } else {
      setBgmPausedByUser(true)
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
        setPaused(false)
        void videoRef.current.play().then(() => setPaused(false)).catch(() => undefined)
      } else {
        videoRef.current.pause()
        setPaused(true)
      }
    } else if (isAlbum) {
      if (paused) {
        // Resume playback (and resume sequential live playback!)
        setPaused(false)
        setSlideLocked(false)
        setBgmPausedByUser(false)
        if (currentSlide && liveDisabledSlideId === currentSlide.id) {
          setLiveDisabledSlideId(null)
          setSlideProgress(0)
          setLiveReplayNonce((n) => n + 1)
        }
        if (audioRef.current && hasPlayableBgm) {
          startBgmPlayback(audioRef.current)
        }
      } else {
        // Pause on current slide (freezes live photo, stops auto-advance, pauses BGM)
        setPaused(true)
        liveVideoRef.current?.pause()
        audioRef.current?.pause()
      }
    }
  }

  const stepSlide = (delta: number) => {
    if (!slides.length) return
    selectSlideIndex(safeSlideIndex + delta, { manual: true })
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
      liveVideoRef.current?.pause()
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
  const currentSlideImageUrl = currentSlide ? (mediaUrl(currentSlide.stream_url) ?? cover) : cover
  const showPauseGlyph = !clearScreen && paused && (
    (isVideo && !needsPreflight && !videoFailed)
    || (isAlbum && (isLiveAlbum || hasPlayableBgm))
  )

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
          {showLive && currentLive ? (
            <video
              ref={liveVideoRef}
              key={`live:${currentLive.id}:${liveReplayNonce}`}
              src={liveUrl}
              poster={currentSlideImageUrl}
              className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`}
              autoPlay={!paused}
              muted={liveVideoMuted}
              playsInline
              preload="auto"
              onTimeUpdate={(e) => {
                const dur = e.currentTarget.duration
                if (Number.isFinite(dur) && dur > 0) {
                  setSlideProgress(Math.min(1, Math.max(0, e.currentTarget.currentTime / dur)))
                }
              }}
              onLoadedMetadata={(e) => {
                if (e.currentTarget.videoWidth === 0 && (currentLive.width == null || currentLive.width > 0)) {
                  setFailedLiveIds((prev) => (prev.includes(currentLive.id) ? prev : [...prev, currentLive.id]))
                }
              }}
              onEnded={handleLiveEnded}
              onError={(e) => {
                if (e.currentTarget.error?.code !== 1) {
                  setFailedLiveIds((prev) => (prev.includes(currentLive.id) ? prev : [...prev, currentLive.id]))
                }
              }}
            />
          ) : (
            <img
              key={`slide:${currentSlide.id}`}
              src={currentSlideImageUrl}
              alt={`图集第 ${safeSlideIndex + 1} 张`}
              className={`feed-media ${objectFit === 'cover' ? 'cover' : ''}`}
              referrerPolicy="no-referrer"
              decoding="async"
            />
          )}

          {slides.length > 1 && (
            <>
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
              <div className="feed-album-segments" role="tablist" aria-label="图集进度">
                {slides.map((s, idx) => {
                  const isCurrent = idx === safeSlideIndex
                  const fillPercent = idx < safeSlideIndex
                    ? 100
                    : isCurrent
                      ? (isLiveAlbum && (!slideLocked || showLive) ? Math.round(slideProgress * 100) : 100)
                      : 0
                  return (
                    <button
                      key={s.id}
                      type="button"
                      role="tab"
                      aria-selected={isCurrent}
                      aria-label={`第 ${idx + 1} 张${liveMap.has(s.sort_order) ? '（实况）' : ''}`}
                      className={`feed-album-segment${isCurrent ? ' is-current' : ''}${idx < safeSlideIndex ? ' is-past' : ''}`}
                      onClick={(e) => { e.stopPropagation(); selectSlideIndex(idx, { manual: true }) }}
                    >
                      <span className="feed-album-segment-track">
                        <span className="feed-album-segment-fill" style={{ width: `${fillPercent}%` }} />
                      </span>
                    </button>
                  )
                })}
              </div>
            </>
          )}

          {bgmUrl && bgm && (
            <audio
              ref={audioRef}
              src={bgmUrl}
              loop
              muted={muted}
              preload={active ? 'auto' : 'metadata'}
              onPlay={() => { setBgmPlaying(true); setAudioBlocked(false) }}
              onPause={() => setBgmPlaying(false)}
              onError={() => { setBgmPlaying(false); setBgmFailedId(bgm.id) }}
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
      {showPauseGlyph && (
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
        hasLiveVideo={currentLivePlayable}
        livePlaying={showLive}
        onToggleLive={toggleLive}
        slideCount={isAlbum ? slides.length : 0}
        slideIndex={safeSlideIndex}
        slideLocked={slideLocked}
        paused={paused}
        isLiveAlbum={isLiveAlbum}
        onResumeAutoSlide={resumeAutoSlide}
        hasBgm={hasPlayableBgm}
        bgmPlaying={bgmPlaying}
        audioBlocked={audioBlocked}
        onToggleBgm={toggleBgm}
        onUnlockAudio={unlockAudio}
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

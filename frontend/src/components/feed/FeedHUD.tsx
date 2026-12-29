import { ChevronLeft, CircleDot, Clock, Ellipsis, Heart, Info, Music2, Play, RefreshCw, Shuffle, Star, Volume2, VolumeX } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { WorkDetail, WorkSummary } from '../../api/types'
import { formatCompact } from '../../utils/format'
import { mediaUrl } from '../../utils/safety'

export type FeedScopeTab = 'all' | 'like' | 'bookmark'
export type FeedOrderMode = 'random' | 'latest'

export function FeedTopBar({
  mode,
  activeTab,
  onTabChange,
  orderMode,
  onToggleOrderMode,
  onReshuffle,
  onBack,
  contextTitle,
  position,
}: {
  mode: 'root' | 'overlay'
  activeTab?: FeedScopeTab
  onTabChange?: (tab: FeedScopeTab) => void
  orderMode?: FeedOrderMode
  onToggleOrderMode?: () => void
  onReshuffle?: () => void
  onBack?: () => void
  contextTitle?: string
  position?: string
}) {
  if (mode === 'overlay') {
    return (
      <header className="feed-topbar">
        <button type="button" className="feed-back-btn" onClick={(e) => { e.stopPropagation(); onBack?.() }} aria-label="返回" title="返回 (Esc)">
          <ChevronLeft size={26} />
        </button>
        {contextTitle && <span className="feed-context-title">{contextTitle}</span>}
        {position && <span className="feed-counter">{position}</span>}
      </header>
    )
  }
  const tabs: { id: FeedScopeTab; label: string }[] = [
    { id: 'all', label: '全部' },
    { id: 'like', label: '喜欢' },
    { id: 'bookmark', label: '收藏' },
  ]
  return (
    <header className="feed-topbar is-root">
      <div className="feed-topbar-leading">
        {orderMode === 'random' && onReshuffle && (
          <button
            type="button"
            className="feed-reshuffle-btn"
            aria-label="换一批随机"
            title="换一批随机 (R)"
            onClick={(e) => { e.stopPropagation(); onReshuffle() }}
          >
            <RefreshCw size={17} />
          </button>
        )}
      </div>
      <div className="feed-topbar-center" role="group" aria-label="首页频道">
        {tabs.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            className="feed-tab-btn"
            aria-pressed={activeTab === id}
            onClick={(e) => {
              e.stopPropagation()
              if (activeTab === id) onReshuffle?.()
              else onTabChange?.(id)
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="feed-topbar-trailing">
        {orderMode && onToggleOrderMode && (
          <button
            type="button"
            className="feed-order-btn"
            aria-pressed={orderMode === 'random'}
            aria-label={orderMode === 'random' ? '当前随机推荐，点击切换为最新' : '当前最近发现，点击切换为随机'}
            title={orderMode === 'random' ? '切换为最新发现' : '切换为随机推荐'}
            onClick={(e) => { e.stopPropagation(); onToggleOrderMode() }}
          >
            {orderMode === 'random' ? <><Shuffle size={15} /><span>随机</span></> : <><Clock size={15} /><span>最新</span></>}
          </button>
        )}
      </div>
    </header>
  )
}

export function FeedHUD({
  work,
  detail,
  liked,
  bookmarked,
  diggCount,
  collectCount,
  interactionPending,
  onToggleLike,
  onToggleBookmark,
  isVideo,
  muted,
  onToggleMute,
  hasLiveVideo,
  livePlaying,
  onToggleLive,
  slideCount,
  slideIndex,
  slideLocked,
  paused,
  isLiveAlbum,
  onResumeAutoSlide,
  hasBgm,
  bgmPlaying,
  audioBlocked,
  onToggleBgm,
  onUnlockAudio,
  onOpenAuthor,
  onOpenDetails,
  onOpenMore,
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
  isVideo: boolean
  muted: boolean
  onToggleMute: () => void
  hasLiveVideo: boolean
  livePlaying: boolean
  onToggleLive: () => void
  slideCount: number
  slideIndex: number
  slideLocked: boolean
  paused: boolean
  isLiveAlbum: boolean
  onResumeAutoSlide?: () => void
  hasBgm: boolean
  bgmPlaying: boolean
  audioBlocked: boolean
  onToggleBgm: () => void
  onUnlockAudio?: () => void
  onOpenAuthor: () => void
  onOpenDetails: () => void
  onOpenMore: () => void
}) {
  const [expandedFor, setExpandedFor] = useState<number | null>(null)
  const expanded = expandedFor === work.id
  const [overflows, setOverflows] = useState(false)
  const descRef = useRef<HTMLDivElement>(null)
  const desc = work.desc_text?.trim() || (work.is_stub ? '上游已失效（无正文快照）' : '')
  const authorName = work.author_nickname || '未知作者'
  const canOpenAuthor = Boolean(detail?.creators?.[0] || work.author_sec_uid)
  const avatarSrc = mediaUrl(work.author_avatar_url)
  const digg = diggCount !== undefined ? diggCount : (detail?.statistics?.digg ?? work.digg_count)
  const collect = collectCount !== undefined ? collectCount : (detail?.statistics?.collect ?? work.collect_count)
  const musicLabel = [detail?.music?.title ?? work.music_title, detail?.music?.author ?? detail?.music_author]
    .filter(Boolean).join(' · ')

  useEffect(() => {
    const el = descRef.current
    if (!el || expanded) return
    const measure = () => setOverflows(el.scrollHeight > el.clientHeight + 2)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [desc, expanded])

  const showAudioSlot = isVideo || hasBgm || hasLiveVideo
  const bgmAudible = hasBgm && bgmPlaying && !muted && !audioBlocked
  const showAlbumPills = hasLiveVideo || slideCount > 1 || (audioBlocked && !muted && !paused)

  return (
    <div className="feed-hud">
      {/* Left info: strictly <= 3 lines */}
      <div className="feed-info" onClick={(e) => e.stopPropagation()}>
        {showAlbumPills && (
          <div className="feed-status-pills">
            {hasLiveVideo && (
              <button
                type="button"
                className={`feed-live-pill${livePlaying && !paused ? ' is-active' : ''}`}
                aria-pressed={livePlaying && !paused}
                aria-label={livePlaying && !paused ? '停止实况动图并停在当前页' : '播放当前实况动图'}
                onClick={onToggleLive}
              >
                <CircleDot size={12} />
                <span>实况 LIVE</span>
              </button>
            )}
            {slideCount > 1 && (
              <span className="feed-slide-pill" aria-label={`第 ${slideIndex + 1} 张，共 ${slideCount} 张`}>
                {slideIndex + 1} / {slideCount}
              </span>
            )}
            {isLiveAlbum && slideCount > 1 && slideLocked && !paused && onResumeAutoSlide && (
              <button
                type="button"
                className="feed-resume-pill"
                onClick={onResumeAutoSlide}
                aria-label="继续逐张自动播放实况图"
              >
                <Play size={11} fill="currentColor" />
                <span>继续连播</span>
              </button>
            )}
            {audioBlocked && !muted && !paused && onUnlockAudio && (
              <button
                type="button"
                className="feed-audio-pill"
                onClick={onUnlockAudio}
                aria-label="开启背景音乐声音"
              >
                <Volume2 size={12} />
                <span>{hasBgm ? '轻触开启配乐' : '轻触开启声音'}</span>
              </button>
            )}
          </div>
        )}
        {canOpenAuthor ? (
          <button
            type="button"
            className="feed-author-link"
            onClick={onOpenAuthor}
            aria-label={`查看作者 ${authorName}`}
          >
            @{authorName}
          </button>
        ) : (
          <span className="feed-author-link is-static">@{authorName}</span>
        )}
        {desc && (
          <div className={`feed-desc-wrap${expanded ? ' expanded' : ''}`}>
            <div ref={descRef} className={`feed-desc-text ${expanded ? 'expanded' : 'clamped'}`}>
              {desc}
            </div>
            {(overflows || expanded) && (
              <button
                type="button"
                className="feed-desc-toggle"
                aria-expanded={expanded}
                onClick={() => setExpandedFor(expanded ? null : work.id)}
              >
                {expanded ? '收起' : '展开'}
              </button>
            )}
          </div>
        )}
        {hasBgm && musicLabel && (
          <div className={`feed-music-line${bgmAudible ? ' is-playing' : ''}`} title={musicLabel}>
            <Music2 size={13} />
            <span className="truncate">{musicLabel}</span>
          </div>
        )}
      </div>

      {/* Right action rail */}
      <div className="feed-rail" onClick={(e) => e.stopPropagation()}>
        {canOpenAuthor ? (
          <button
            type="button"
            className="feed-rail-avatar"
            onClick={onOpenAuthor}
            aria-label={`进入 ${authorName} 主页`}
            title={authorName}
          >
            {avatarSrc ? <img src={avatarSrc} alt="" referrerPolicy="no-referrer" decoding="async" /> : (Array.from(authorName.trim())[0] ?? '·')}
          </button>
        ) : (
          <span className="feed-rail-avatar is-static" aria-label={authorName} title={authorName}>
            {avatarSrc ? <img src={avatarSrc} alt="" referrerPolicy="no-referrer" decoding="async" /> : (Array.from(authorName.trim())[0] ?? '·')}
          </span>
        )}

        <button
          type="button"
          className={`feed-rail-btn${liked ? ' is-liked' : ''}${interactionPending ? ' is-pending' : ''}`}
          aria-pressed={liked}
          aria-label={liked ? '取消点赞' : '点赞'}
          disabled={interactionPending}
          onClick={onToggleLike}
        >
          <Heart size={28} fill={liked ? 'currentColor' : 'none'} />
          <span>{digg != null ? formatCompact(digg) : '赞'}</span>
        </button>

        <button
          type="button"
          className={`feed-rail-btn${bookmarked ? ' is-bookmarked' : ''}${interactionPending ? ' is-pending' : ''}`}
          aria-pressed={bookmarked}
          aria-label={bookmarked ? '取消收藏' : '收藏'}
          disabled={interactionPending}
          onClick={onToggleBookmark}
        >
          <Star size={28} fill={bookmarked ? 'currentColor' : 'none'} />
          <span>{collect != null ? formatCompact(collect) : '收藏'}</span>
        </button>

        {showAudioSlot && (
          hasBgm ? (
            <button
              type="button"
              className={`feed-rail-btn ${bgmAudible ? '' : 'muted-icon'}`}
              aria-pressed={bgmAudible}
              aria-label={bgmAudible ? '暂停背景音乐' : muted ? '取消静音并播放背景音乐' : '播放背景音乐'}
              onClick={onToggleBgm}
            >
              <Music2 size={26} />
              <span>{bgmAudible ? '配乐' : muted ? '静音' : '已停'}</span>
            </button>
          ) : (
            <button
              type="button"
              className={`feed-rail-btn ${muted ? 'muted-icon' : ''}`}
              aria-pressed={muted}
              aria-label={muted ? '取消静音' : '静音'}
              onClick={onToggleMute}
            >
              {muted ? <VolumeX size={26} /> : <Volume2 size={26} />}
              <span>{muted ? '静音' : '声音'}</span>
            </button>
          )
        )}

        <button
          type="button"
          className="feed-rail-btn"
          aria-label="查看详情"
          onClick={onOpenDetails}
        >
          <Info size={26} />
          <span>详情</span>
        </button>

        <button
          type="button"
          className="feed-rail-btn"
          aria-label="更多操作"
          onClick={onOpenMore}
        >
          <Ellipsis size={26} />
          <span>更多</span>
        </button>
      </div>
    </div>
  )
}

import {
  Check, ChevronDown, ChevronUp, Clock, Copy, Download, ExternalLink, EyeOff, Maximize2, Minimize2,
  Music2, PlaySquare, RefreshCw, Shuffle, User, Volume2, VolumeX,
} from 'lucide-react'
import { useCallback, useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { RawVariant, WorkDetail, WorkSummary } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate, onStream } from '../../stores/updates'
import { pickRetryAccount, withAccountParam } from '../../utils/accounts'
import { applyInteractionResult, applyOptimisticInteraction, formatInteractionToast, resolveInteractionState } from '../../utils/interactions'
import { errorText } from '../../utils/labels'
import { editing, mediaUrl, readPreference, savePreference, trustedShareUrl } from '../../utils/safety'
import { AccountSelect } from '../AccountSelect'
import { Disclosure } from '../Disclosure'
import { useShellUI } from '../Layout/ShellContext'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { ErrorNotice } from '../ui'
import { orderedSlides } from '../works/MediaStage'
import { RawJson } from '../works/RawJson'
import { Overview, Technical } from '../works/WorkInspector'
import { BottomSheet } from './BottomSheet'
import { FeedTopBar } from './FeedHUD'
import type { FeedOrderMode, FeedScopeTab } from './FeedHUD'
import { FeedSlide } from './FeedSlide'
import type { FeedSlideHandle } from './FeedSlide'

const speedOptions = [0.5, 0.75, 1, 1.25, 1.5, 2] as const
const mutedKey = 'dy_vault_feed_muted'
const rateKey = 'dy_vault_feed_rate'
const fitKey = 'dy_vault_feed_fit'
const autoAdvanceKey = 'dy_vault_feed_auto_advance'
const MAX_DETAILS_CACHE = 28

type SheetTab = 'detail' | 'actions'

function putDetailLru(prev: Map<number, WorkDetail>, id: number, detail: WorkDetail) {
  const next = new Map(prev)
  next.delete(id)
  next.set(id, detail)
  while (next.size > MAX_DETAILS_CACHE) {
    const oldest = next.keys().next().value
    if (oldest === undefined) break
    next.delete(oldest)
  }
  return next
}

export function ImmersiveFeed({
  works,
  initialWorkId,
  mode,
  activeTab,
  onTabChange,
  orderMode,
  onToggleOrderMode,
  onReshuffle,
  onClose,
  onActiveWorkChange,
  onLoadMore,
  hasMore = false,
  loadingMore = false,
  loadMoreError = false,
  onRetryLoadMore,
  contextTitle,
}: {
  works: WorkSummary[]
  initialWorkId?: number
  mode: 'root' | 'overlay'
  activeTab?: FeedScopeTab
  onTabChange?: (tab: FeedScopeTab) => void
  orderMode?: FeedOrderMode
  onToggleOrderMode?: () => void
  onReshuffle?: () => void
  onClose?: () => void
  onActiveWorkChange?: (work: WorkSummary, index: number) => void
  onLoadMore?: () => void
  hasMore?: boolean
  loadingMore?: boolean
  loadMoreError?: boolean
  onRetryLoadMore?: () => void
  contextTitle?: string
}) {
  const navigate = useNavigate()
  const { activeAccounts, accountMap, showAccountContext, selectedAccount, selectedAccountId, updateJob, notify, writePause } = useVault()
  const { clearScreen, setClearScreen } = useShellUI()

  const initialIdx = initialWorkId ? Math.max(0, works.findIndex((w) => w.id === initialWorkId)) : 0
  const [activeIndex, setActiveIndex] = useState(initialIdx)
  const [detailsMap, setDetailsMap] = useState<Map<number, WorkDetail>>(() => new Map())
  const [summaryOverrides, setSummaryOverrides] = useState<Map<number, WorkSummary>>(() => new Map())
  const [pendingInteractions, setPendingInteractions] = useState<ReadonlySet<number>>(() => new Set())
  const pendingInteractionRef = useRef<Set<number>>(new Set())
  const [activeSlidePos, setActiveSlidePos] = useState<{ workId: number; index: number } | null>(null)
  const inflightRef = useRef<Set<number>>(new Set())
  const scrollerRef = useRef<HTMLDivElement>(null)
  const slideRefs = useRef<Map<number, FeedSlideHandle>>(new Map())
  const activeSlideRef = useRef<FeedSlideHandle | null>(null)
  const didInitialScroll = useRef(false)
  const scrollLockRef = useRef<{ target: number; until: number } | null>(null)

  // Preferences
  const [muted, setMuted] = useState(() => readPreference(mutedKey) === 'true')
  const [playbackRate, setPlaybackRate] = useState(() => {
    const saved = Number(readPreference(rateKey))
    return speedOptions.includes(saved as (typeof speedOptions)[number]) ? saved : 1
  })
  const [objectFit, setObjectFit] = useState<'contain' | 'cover'>(() =>
    readPreference(fitKey) === 'cover' ? 'cover' : 'contain'
  )
  const [autoAdvance, setAutoAdvance] = useState(() => readPreference(autoAdvanceKey) === 'true')

  // Sheet state
  const [sheetOpen, setSheetOpen] = useState(false)
  const [sheetTab, setSheetTab] = useState<SheetTab>('detail')
  const [rawOpen, setRawOpen] = useState(false)
  const [rawRequest, setRawRequest] = useState<{ variant: RawVariant }>()
  const [copiedId, setCopiedId] = useState(false)
  const rawId = useId()
  const action = useAction()
  const [chosenRetryId, setChosenRetryId] = useState<number>()

  const safeIndex = Math.min(activeIndex, Math.max(0, works.length - 1))
  const baseWork = works[safeIndex]
  const currentWork = baseWork ? (summaryOverrides.get(baseWork.id) ?? baseWork) : undefined
  const currentDetail = currentWork ? detailsMap.get(currentWork.id) : undefined

  // Clean up clearScreen on unmount
  useEffect(() => () => setClearScreen(false), [setClearScreen])

  // Initial scroll to initialWorkId
  useEffect(() => {
    if (didInitialScroll.current || !works.length || !scrollerRef.current) return
    didInitialScroll.current = true
    if (initialIdx > 0) {
      scrollerRef.current.scrollTo({ top: initialIdx * scrollerRef.current.clientHeight, behavior: 'instant' })
    }
  }, [initialIdx, works.length])

  // Observe active slide via IntersectionObserver (with scroll-lock guard)
  useEffect(() => {
    const scroller = scrollerRef.current
    if (!scroller || !works.length) return
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting && entry.intersectionRatio >= 0.65) {
            const idx = Number((entry.target as HTMLElement).dataset.index)
            if (Number.isInteger(idx) && idx >= 0 && idx < works.length) {
              const lock = scrollLockRef.current
              if (lock && performance.now() < lock.until && idx !== lock.target) continue
              if (lock && idx === lock.target) scrollLockRef.current = null
              setActiveIndex(idx)
            }
          }
        }
      },
      { root: scroller, threshold: [0.65] }
    )
    const slides = scroller.querySelectorAll<HTMLElement>('[data-index]')
    slides.forEach((el) => observer.observe(el))
    return () => observer.disconnect()
  }, [works.length])

  // Notify parent when active work changes
  const notifyActive = useEffectEvent((work: WorkSummary, index: number) => {
    onActiveWorkChange?.(work, index)
  })
  useEffect(() => {
    const work = works[safeIndex]
    if (work) notifyActive(work, safeIndex)
  }, [safeIndex, works])

  // Prefetch work details for [active-1, active, active+1] with LRU cap
  const detailsRef = useRef(detailsMap)
  useEffect(() => {
    detailsRef.current = detailsMap
  }, [detailsMap])

  const fetchDetail = useCallback(async (id: number, force = false) => {
    if (!force && (detailsRef.current.has(id) || inflightRef.current.has(id))) return
    inflightRef.current.add(id)
    try {
      const detail = await api.work(id, undefined, selectedAccountId)
      setDetailsMap((prev) => putDetailLru(prev, id, detail))
    } catch {
      // Errors surface silently in slide fallback; user can retry opening detail
    } finally {
      inflightRef.current.delete(id)
    }
  }, [selectedAccountId])

  useEffect(() => {
    const controller = new AbortController()
    const targets = [safeIndex - 1, safeIndex, safeIndex + 1]
    for (const idx of targets) {
      const item = works[idx]
      if (!item || detailsRef.current.has(item.id) || inflightRef.current.has(item.id)) continue
      inflightRef.current.add(item.id)
      api.work(item.id, controller.signal, selectedAccountId)
        .then((detail) => {
          if (controller.signal.aborted) return
          setDetailsMap((prev) => putDetailLru(prev, item.id, detail))
        })
        .catch(() => undefined)
        .finally(() => {
          inflightRef.current.delete(item.id)
        })
    }
    return () => controller.abort()
  }, [safeIndex, works, selectedAccountId])

  // Refresh active work on SSE archive / interaction updates
  useEffect(() => {
    const stopArchived = onStream('work.archived', ({ work_id }) => {
      if (detailsRef.current.has(work_id)) void fetchDetail(work_id, true)
    })
    const stopInteraction = onStream('work.interaction_updated', (event) => {
      if (detailsRef.current.has(event.work_id)) void fetchDetail(event.work_id, true)
    })
    return () => { stopArchived(); stopInteraction() }
  }, [fetchDetail])

  const mutateInteraction = useCallback(async (
    work: WorkSummary,
    actionKind: 'like' | 'bookmark' | 'sync',
    nextValue?: boolean,
  ) => {
    if (pendingInteractionRef.current.has(work.id)) return
    if (selectedAccount?.is_archived) {
      notify('当前所选账号已归档，请切换账号后操作。', 'warn')
      return
    }
    const existingSummary = summaryOverrides.get(work.id) ?? work
    const existingDetail = detailsRef.current.get(work.id)
    pendingInteractionRef.current.add(work.id)
    setPendingInteractions(new Set(pendingInteractionRef.current))

    // Optimistic toggle for responsive feel
    if (actionKind !== 'sync' && nextValue !== undefined) {
      setSummaryOverrides((prev) => new Map(prev).set(work.id, applyOptimisticInteraction(existingSummary, actionKind, nextValue, selectedAccountId)))
      if (existingDetail) {
        setDetailsMap((prev) => putDetailLru(prev, work.id, applyOptimisticInteraction(existingDetail, actionKind, nextValue, selectedAccountId)))
      }
    }

    try {
      const result = actionKind === 'sync'
        ? await api.syncWorkInteraction(work.id, { account_id: selectedAccountId ?? null, direction: 'auto' })
        : await api.setWorkInteraction(work.id, {
            account_id: selectedAccountId ?? null,
            ...(actionKind === 'like' ? { liked: nextValue } : { bookmarked: nextValue }),
          })
      setSummaryOverrides((prev) => new Map(prev).set(work.id, applyInteractionResult(existingSummary, result, selectedAccountId)))
      const latestDetail = detailsRef.current.get(work.id)
      if (latestDetail) {
        setDetailsMap((prev) => putDetailLru(prev, work.id, applyInteractionResult(latestDetail, result, selectedAccountId)))
      }
      const toast = formatInteractionToast(actionKind, nextValue, result, accountMap, showAccountContext)
      notify(toast.text, toast.tone)
      invalidate(`work:${work.id}`, 'library', 'stats')
    } catch (error) {
      setSummaryOverrides((prev) => {
        const next = new Map(prev)
        next.set(work.id, existingSummary)
        return next
      })
      if (existingDetail) {
        setDetailsMap((prev) => putDetailLru(prev, work.id, existingDetail))
      }
      notify(error instanceof ApiError ? errorText(error.code, error.message) : '操作失败，请稍后重试。', 'danger')
    } finally {
      pendingInteractionRef.current.delete(work.id)
      setPendingInteractions(new Set(pendingInteractionRef.current))
    }
  }, [accountMap, notify, selectedAccount?.is_archived, selectedAccountId, showAccountContext, summaryOverrides])

  // Trigger infinite loading when near end
  useEffect(() => {
    if (hasMore && !loadingMore && !loadMoreError && works.length > 0 && safeIndex >= works.length - 3) {
      onLoadMore?.()
    }
  }, [safeIndex, works.length, hasMore, loadingMore, loadMoreError, onLoadMore])

  const scrollToIndex = useCallback((idx: number) => {
    const scroller = scrollerRef.current
    if (!scroller) return
    const clamped = Math.min(works.length - 1, Math.max(0, idx))
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    scrollLockRef.current = reduced ? null : { target: clamped, until: performance.now() + 480 }
    scroller.scrollTo({ top: clamped * scroller.clientHeight, behavior: reduced ? 'instant' : 'smooth' })
    setActiveIndex(clamped)
  }, [works.length])

  const toggleMute = useCallback(() => {
    setMuted((prev) => {
      const next = !prev
      savePreference(mutedKey, String(next))
      return next
    })
  }, [])

  const setSpeed = (rate: number) => {
    savePreference(rateKey, String(rate))
    setPlaybackRate(rate)
  }

  const toggleFit = useCallback(() => {
    setObjectFit((prev) => {
      const next = prev === 'cover' ? 'contain' : 'cover'
      savePreference(fitKey, next)
      return next
    })
  }, [])

  const toggleAutoAdvance = () => {
    setAutoAdvance((prev) => {
      const next = !prev
      savePreference(autoAdvanceKey, String(next))
      return next
    })
  }

  const openSheet = (tab: SheetTab) => {
    setSheetTab(tab)
    setSheetOpen(true)
    if (currentWork && !detailsRef.current.has(currentWork.id)) void fetchDetail(currentWork.id)
  }

  const openDetailsViaKey = useEffectEvent(() => {
    openSheet('detail')
  })

  const openAuthor = useCallback((work: WorkSummary, detail?: WorkDetail) => {
    const creator = detail?.creators?.[0]
    if (creator) {
      void navigate(`/creators/${creator.creator_id}`)
    } else if (work.author_sec_uid) {
      void navigate(withAccountParam(`/authors/${encodeURIComponent(work.author_sec_uid)}`, selectedAccountId))
    }
  }, [navigate, selectedAccountId])

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (editing(event.target) || event.ctrlKey || event.metaKey || event.altKey) return
      if (sheetOpen) return
      if (event.key === 'Escape') {
        if (clearScreen) { setClearScreen(false); return }
        if (mode === 'overlay') { event.preventDefault(); onClose?.() }
        return
      }
      const key = event.key.toLowerCase()
      if (event.key === 'ArrowDown' || key === 'j') {
        event.preventDefault()
        scrollToIndex(safeIndex + 1)
      } else if (event.key === 'ArrowUp' || key === 'k') {
        event.preventDefault()
        scrollToIndex(safeIndex - 1)
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        activeSlideRef.current?.stepSlide(-1)
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        activeSlideRef.current?.stepSlide(1)
      } else if (event.key === ' ') {
        event.preventDefault()
        activeSlideRef.current?.togglePlay()
      } else if (key === 'm') {
        event.preventDefault()
        toggleMute()
      } else if (key === 'i') {
        event.preventDefault()
        openDetailsViaKey()
      } else if (key === 'f') {
        event.preventDefault()
        toggleFit()
      } else if (key === 'r' && mode === 'root' && orderMode === 'random') {
        event.preventDefault()
        onReshuffle?.()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [sheetOpen, clearScreen, setClearScreen, mode, orderMode, onReshuffle, onClose, scrollToIndex, safeIndex, toggleMute, toggleFit])

  const owners = (currentDetail ?? currentWork)?.accounts ?? []
  const retryAccount = activeAccounts.find(({ id }) => id === chosenRetryId) ?? pickRetryAccount(activeAccounts, owners, selectedAccountId)
  const retryDisabled = !!writePause || Boolean(selectedAccount?.is_archived) || !retryAccount || action.pending
  const retrySelector = writePause ? <small className="muted">{writePause.message}下载重试。</small>
    : activeAccounts.length > 1 && !selectedAccount?.is_archived
      ? <AccountSelect accounts={activeAccounts} value={retryAccount?.id} onChange={setChosenRetryId}
        label="重试账号" disabled={action.pending} /> : undefined

  const retryWork = () => {
    if (!currentWork || currentWork.is_local_id || retryDisabled || !retryAccount) return
    void action.run(async () => {
      const job = await api.retryWork(currentWork.id, retryAccount.id)
      updateJob(job)
      refreshAfterJob()
      invalidate(`work:${currentWork.id}`)
      void fetchDetail(currentWork.id, true)
      notify(`重试任务 #${job.id} 已入队`)
    })
  }

  // Current slide download URL (fix: use active slide index for albums instead of always index 0)
  const currentSlides = orderedSlides(currentDetail)
  const currentSlidePos = currentWork && activeSlidePos?.workId === currentWork.id
    ? Math.min(activeSlidePos.index, Math.max(0, currentSlides.length - 1))
    : 0
  const primaryDownload = currentDetail?.media_assets.find((a) => a.role === 'video_primary' && a.status === 'ready')?.download_url
  const activeImageDownload = currentSlides[currentSlidePos]?.status === 'ready' ? currentSlides[currentSlidePos]?.download_url : undefined
  const downloadUrl = mediaUrl(primaryDownload ?? activeImageDownload)
  const currentBgm = currentSlides.length > 0
    ? currentDetail?.media_assets.find((a) => a.role === 'audio_bgm' && a.status === 'ready')
    : undefined
  const canOpenCurrentAuthor = Boolean(currentDetail?.creators?.[0] || currentWork?.author_sec_uid)
  const shareUrl = trustedShareUrl((currentDetail ?? currentWork)?.share_url ?? null)

  const copyId = async () => {
    if (!currentWork) return
    try {
      await navigator.clipboard.writeText(currentWork.aweme_id)
      setCopiedId(true)
      setTimeout(() => setCopiedId(false), 1500)
    } catch {
      notify(`作品 ID：${currentWork.aweme_id}`, 'neutral')
    }
  }

  const openRaw = (variant: RawVariant) => {
    setRawRequest({ variant })
    setSheetTab('detail')
    setRawOpen(true)
  }

  const position = mode === 'overlay' && works.length > 0 ? `${safeIndex + 1} / ${works.length}` : undefined

  return (
    <div
      className="feed-root"
      data-overlay={mode === 'overlay' ? 'true' : undefined}
      data-clear-screen={clearScreen ? 'true' : undefined}
    >
      <FeedTopBar
        mode={mode}
        activeTab={activeTab}
        onTabChange={(tab) => {
          setActiveIndex(0)
          didInitialScroll.current = true
          scrollerRef.current?.scrollTo({ top: 0, behavior: 'instant' })
          onTabChange?.(tab)
        }}
        orderMode={orderMode}
        onToggleOrderMode={onToggleOrderMode}
        onReshuffle={onReshuffle}
        onBack={onClose}
        contextTitle={contextTitle}
        position={position}
      />

      {/* Desktop quick vertical navigation */}
      <div className="feed-desktop-nav" aria-label="切换作品">
        <button type="button" onClick={() => scrollToIndex(safeIndex - 1)} disabled={safeIndex <= 0} aria-label="上一条作品" title="上一条 (↑ / K)">
          <ChevronUp size={20} />
        </button>
        <button type="button" onClick={() => scrollToIndex(safeIndex + 1)} disabled={safeIndex >= works.length - 1 && !hasMore} aria-label="下一条作品" title="下一条 (↓ / J)">
          <ChevronDown size={20} />
        </button>
      </div>

      <div ref={scrollerRef} className="feed-scroller">
        {works.map((rawWork, idx) => {
          const work = summaryOverrides.get(rawWork.id) ?? rawWork
          const isActive = idx === safeIndex
          const isNear = Math.abs(idx - safeIndex) <= 1
          const detail = detailsMap.get(work.id)
          const interaction = resolveInteractionState(work, detail, selectedAccountId)
          return (
            <div key={work.id} data-index={idx} style={{ scrollSnapAlign: 'start', scrollSnapStop: 'always' }}>
              <FeedSlide
                work={work}
                detail={detail}
                liked={interaction.liked}
                bookmarked={interaction.bookmarked}
                diggCount={interaction.diggCount}
                collectCount={interaction.collectCount}
                interactionPending={pendingInteractions.has(work.id)}
                onToggleLike={() => void mutateInteraction(work, 'like', !interaction.liked)}
                onToggleBookmark={() => void mutateInteraction(work, 'bookmark', !interaction.bookmarked)}
                active={isActive}
                near={isNear}
                muted={muted}
                playbackRate={playbackRate}
                objectFit={objectFit}
                autoAdvance={autoAdvance}
                clearScreen={clearScreen}
                onExitClearScreen={() => setClearScreen(false)}
                onToggleMute={toggleMute}
                onOpenAuthor={() => openAuthor(work, detail)}
                onOpenDetails={() => openSheet('detail')}
                onOpenMore={() => openSheet('actions')}
                onSlideIndexChange={(slideIdx) => {
                  setActiveSlidePos({ workId: work.id, index: slideIdx })
                }}
                onVideoEnded={() => {
                  if (idx < works.length - 1) scrollToIndex(idx + 1)
                }}
                onEdgeSwipeBack={mode === 'overlay' ? onClose : undefined}
                isOverlay={mode === 'overlay'}
                handleRef={(handle) => {
                  if (handle) slideRefs.current.set(work.id, handle)
                  else slideRefs.current.delete(work.id)
                  if (isActive) activeSlideRef.current = handle
                }}
              />
            </div>
          )
        })}
      </div>

      {loadMoreError && onRetryLoadMore && safeIndex >= works.length - 2 && (
        <div className="feed-load-more-bar" role="status">
          <span>加载更多失败</span>
          <button type="button" className="text-button" onClick={onRetryLoadMore}>重试</button>
        </div>
      )}

      <BottomSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        ariaLabel={sheetTab === 'detail' ? '作品详情' : '播放与更多操作'}
        header={
          <div className="sheet-tabs" role="group" aria-label="面板视图">
            <button type="button" className="sheet-tab" aria-pressed={sheetTab === 'detail'} onClick={() => setSheetTab('detail')}>
              详情
            </button>
            <button type="button" className="sheet-tab" aria-pressed={sheetTab === 'actions'} onClick={() => setSheetTab('actions')}>
              播放与操作
            </button>
          </div>
        }
      >
        {sheetTab === 'detail' ? (
          currentDetail ? (
            <div className="stack">
              <Overview
                work={currentDetail}
                retry={retryWork}
                retryDisabled={retryDisabled}
                retrySelector={retrySelector}
                error={action.error}
                openImportRaw={() => openRaw('import_source')}
                interactionPending={currentWork ? pendingInteractions.has(currentWork.id) : false}
                onToggleLike={currentWork ? () => {
                  const s = resolveInteractionState(currentWork, currentDetail, selectedAccountId)
                  void mutateInteraction(currentWork, 'like', !s.liked)
                } : undefined}
                onToggleBookmark={currentWork ? () => {
                  const s = resolveInteractionState(currentWork, currentDetail, selectedAccountId)
                  void mutateInteraction(currentWork, 'bookmark', !s.bookmarked)
                } : undefined}
                onSyncInteraction={currentWork ? () => void mutateInteraction(currentWork, 'sync') : undefined}
              />
              <Disclosure variant="surface" title="技术参数与资产清单" lazy>
                <Technical
                  work={currentDetail}
                  retry={retryWork}
                  retryDisabled={retryDisabled}
                  retrySelector={retrySelector}
                />
              </Disclosure>
              <Disclosure id={rawId} className="raw-snapshot" variant="surface" title="原始快照 JSON" open={rawOpen} onOpenChange={setRawOpen} lazy>
                <RawJson work={currentDetail} active={sheetOpen && sheetTab === 'detail' && rawOpen} request={rawRequest} />
              </Disclosure>
            </div>
          ) : (
            <div className="stack" aria-busy="true">
              <div className="skeleton skeleton-line" />
              <div className="skeleton skeleton-line short" />
              <div className="skeleton skeleton-line" />
            </div>
          )
        ) : (
          <div className="sheet-actions">
            <div>
              <div className="sheet-section-title">播放倍速</div>
              <div className="speed-row" role="group" aria-label="播放倍速">
                {speedOptions.map((rate) => (
                  <button
                    key={rate}
                    type="button"
                    className="speed-chip"
                    aria-pressed={playbackRate === rate}
                    onClick={() => setSpeed(rate)}
                  >
                    {rate}×
                  </button>
                ))}
              </div>
            </div>

            <div className="sheet-toggle-grid">
              <button type="button" className="sheet-tile" aria-pressed={clearScreen} onClick={() => { setClearScreen(!clearScreen); setSheetOpen(false) }}>
                <EyeOff size={18} />
                <span>{clearScreen ? '退出清屏' : '清屏模式'}</span>
              </button>
              <button type="button" className="sheet-tile" aria-pressed={autoAdvance} onClick={toggleAutoAdvance}>
                <PlaySquare size={18} />
                <span>{autoAdvance ? '自动连播：开' : '自动连播：关'}</span>
              </button>
              <button type="button" className="sheet-tile" aria-pressed={objectFit === 'cover'} onClick={toggleFit}>
                {objectFit === 'cover' ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
                <span>{objectFit === 'cover' ? '画面铺满' : '完整适应'}</span>
              </button>
              <button type="button" className="sheet-tile" aria-pressed={muted} onClick={toggleMute}>
                {muted ? <VolumeX size={18} /> : <Volume2 size={18} />}
                <span>{muted ? '已静音' : '声音开启'}</span>
              </button>
            </div>

            <div className="sheet-list">
              {mode === 'root' && orderMode && onToggleOrderMode && (
                <button type="button" onClick={() => { setSheetOpen(false); onToggleOrderMode() }}>
                  {orderMode === 'random' ? <Clock size={18} /> : <Shuffle size={18} />}
                  <span>{orderMode === 'random' ? '切换为最近发现' : '切换为随机推荐'}</span>
                </button>
              )}
              {mode === 'root' && orderMode === 'random' && onReshuffle && (
                <button type="button" onClick={() => { setSheetOpen(false); onReshuffle() }}>
                  <RefreshCw size={18} />
                  <span>换一批随机</span>
                </button>
              )}
              {currentWork && canOpenCurrentAuthor && (
                <button type="button" onClick={() => { setSheetOpen(false); openAuthor(currentWork, currentDetail) }}>
                  <User size={18} />
                  <span>进入作者主页</span>
                </button>
              )}
              {currentBgm && (
                <button type="button" onClick={() => { activeSlideRef.current?.toggleBgm() }}>
                  <Music2 size={18} />
                  <span>切换背景音乐</span>
                </button>
              )}
              {downloadUrl && (
                <a href={downloadUrl} download>
                  <Download size={18} />
                  <span>{currentSlides.length > 0 ? `下载当前图片（第 ${currentSlidePos + 1} 张）` : '下载原文件'}</span>
                </a>
              )}
              {shareUrl && (
                <a href={shareUrl} target="_blank" rel="noopener noreferrer">
                  <ExternalLink size={18} />
                  <span>在抖音打开原作品</span>
                </a>
              )}
              <button type="button" onClick={() => void copyId()}>
                {copiedId ? <Check size={18} /> : <Copy size={18} />}
                <span>{copiedId ? '已复制作品 ID' : '复制作品 ID'}</span>
              </button>
              {currentWork && !currentWork.is_local_id && currentDetail?.media_assets.some((a) => a.status === 'failed') && (
                <button type="button" disabled={retryDisabled} onClick={retryWork}>
                  <RefreshCw size={18} />
                  <span>重试下载失败资产</span>
                </button>
              )}
            </div>

            {action.error != null && <ErrorNotice error={action.error} />}
          </div>
        )}
      </BottomSheet>
    </div>
  )
}

export function ImmersiveFeedOverlay({
  works,
  initialWorkId,
  onClose,
  onActiveWorkChange,
  onLoadMore,
  hasMore,
  loadingMore,
  contextTitle,
}: {
  works: WorkSummary[]
  initialWorkId: number
  onClose: () => void
  onActiveWorkChange?: (work: WorkSummary, index: number) => void
  onLoadMore?: () => void
  hasMore?: boolean
  loadingMore?: boolean
  contextTitle?: string
}) {
  const { setOverlayOpen } = useShellUI()
  const [closing, setClosing] = useState(false)
  const closingRef = useRef(false)
  const overlayRef = useRef<HTMLDivElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => {
    setOverlayOpen(true)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      setOverlayOpen(false)
      document.body.style.overflow = prevOverflow
      clearTimeout(timer.current)
    }
  }, [setOverlayOpen])

  const handleClose = useCallback(() => {
    if (closingRef.current) return
    closingRef.current = true
    // Immediately pause any playing media to avoid audio leak during exit transition
    overlayRef.current?.querySelectorAll('video, audio').forEach((el) => {
      if (el instanceof HTMLMediaElement) el.pause()
    })
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reduced) {
      onClose()
      return
    }
    setClosing(true)
    timer.current = setTimeout(onClose, 180)
  }, [onClose])

  return (
    <div ref={overlayRef} className="feed-overlay" data-closing={closing ? 'true' : undefined}>
      <ImmersiveFeed
        works={works}
        initialWorkId={initialWorkId}
        mode="overlay"
        onClose={handleClose}
        onActiveWorkChange={onActiveWorkChange}
        onLoadMore={onLoadMore}
        hasMore={hasMore}
        loadingMore={loadingMore}
        contextTitle={contextTitle}
      />
    </div>
  )
}

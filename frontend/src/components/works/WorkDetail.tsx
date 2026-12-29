import { ArrowDown, ArrowLeft, ArrowUp, X } from 'lucide-react'
import { useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { RawVariant, WorkSummary } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { updates, invalidate, invalidateSoon, onStream } from '../../stores/updates'
import { pickRetryAccount, withAccountParam } from '../../utils/accounts'
import { applyInteractionResult, formatInteractionToast, resolveInteractionState } from '../../utils/interactions'
import { errorText } from '../../utils/labels'
import { AccountSelect } from '../AccountSelect'
import { editing, positiveId } from '../../utils/safety'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { Disclosure } from '../Disclosure'
import { Dialog, EmptyState, ErrorNotice } from '../ui'
import { FullscreenButton, MediaStage, orderedSlides, toggleFullscreen } from './MediaStage'
import { RawJson } from './RawJson'
import { ExternalWorkLink, Overview, Technical } from './WorkInspector'

type DetailProps = {
  workId: number; summary?: WorkSummary; close: () => void; previous?: () => void; next?: () => void; position?: string
}
type Tab = 'overview' | 'technical'
const tabs: Record<Tab, string> = { overview: '概览', technical: '文件与详情' }

function DetailContent({ workId, summary, close, previous, next, position, modal = false }: DetailProps & { modal?: boolean }) {
  const { activeAccounts, accountMap, showAccountContext, selectedAccount, selectedAccountId, updateJob, notify, writePause } = useVault()
  const heading = useId()
  const data = useResource(`${workId}:${selectedAccountId ?? 'all'}`, (signal) => api.work(workId, signal, selectedAccountId), `work:${workId}`)
  const [interactionPending, setInteractionPending] = useState(false)
  const reload = data.reload
  useEffect(() => {
    updates.addEventListener('work-creators', reload)
    updates.addEventListener('works', reload)
    return () => {
      updates.removeEventListener('work-creators', reload)
      updates.removeEventListener('works', reload)
    }
  }, [reload])
  const work = data.data
  useEffect(() => onStream('account.status_changed', ({ account_id }) => {
    if (work?.accounts.some(({ id }) => id === account_id) || work?.media_assets.some(({ retry_state }) =>
      retry_state === 'scheduled' || retry_state === 'paused_account')) invalidateSoon(`work:${workId}`)
  }), [work, workId])
  const action = useAction()
  const [chosenRetryId, setChosenRetryId] = useState<number>()
  const owners = (work ?? summary)?.accounts ?? []
  const retryAccount = activeAccounts.find(({ id }) => id === chosenRetryId) ?? pickRetryAccount(activeAccounts, owners, selectedAccountId)
  const retryDisabled = !!writePause || Boolean(selectedAccount?.is_archived) || !retryAccount || action.pending
  const retrySelector = writePause ? <small className="muted">{writePause.message}下载重试。</small>
    : activeAccounts.length > 1 && !selectedAccount?.is_archived
    ? <AccountSelect accounts={activeAccounts} value={retryAccount?.id} onChange={setChosenRetryId}
      label="重试账号" disabled={action.pending} /> : undefined
  const [tab, setTab] = useState<Tab>('overview')
  const [rawOpen, setRawOpen] = useState(false)
  const [rawRequest, setRawRequest] = useState<{ variant: RawVariant }>()
  const [technicalVisited, setTechnicalVisited] = useState(false)
  const rawId = useId()
  const inspector = useRef<HTMLDivElement>(null)
  const workReady = Boolean(work)
  useEffect(() => {
    if (!rawRequest || !workReady || tab !== 'technical') return
    const section = document.getElementById(rawId)
    section?.querySelector('button')?.focus({ preventScroll: true })
    section?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' })
  }, [rawId, rawRequest, workReady, tab])
  function selectTab(nextTab: Tab) {
    if (nextTab === tab) return
    if (nextTab === 'technical') setTechnicalVisited(true)
    setRawRequest(undefined)
    setTab(nextTab)
    inspector.current?.scrollTo({ top: 0 })
  }
  const [index, setIndex] = useState(0)
  const [autoCarousel, setAutoCarousel] = useState(true)
  const [albumPaused, setAlbumPaused] = useState(false)
  const [zoom, setZoom] = useState(false)
  const video = useRef<HTMLVideoElement>(null)
  const audio = useRef<HTMLAudioElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const slides = orderedSlides(work)
  const album = work?.work_type === 'image_album' || work?.work_type === 'live_album'
  const validIndex = Math.min(index, Math.max(0, slides.length - 1))
  function selectSlide(value: number) {
    if (value >= 0 && value < slides.length) {
      setAutoCarousel(false)
      setIndex(value)
      setZoom(false)
    }
  }
  function advanceSlide(value: number) {
    if (value >= 0 && value < slides.length) {
      setIndex(value)
      setZoom(false)
    }
  }
  const keydown = useEffectEvent((event: KeyboardEvent) => {
    if (editing(event.target) || event.ctrlKey || event.metaKey || event.altKey) return
    const topDialog = Array.from(document.querySelectorAll('dialog[open]')).at(-1)
    if (topDialog && !topDialog.contains(frame.current)) return
    const control = event.target instanceof Element && event.target.closest('video,audio,button,a,summary')
    if (event.key === 'Escape' && !modal) {
      if (zoom) setZoom(false)
      else close()
      return
    }
    if (event.key === ' ' && !control) {
      if (album) {
        event.preventDefault()
        if (albumPaused) {
          setAlbumPaused(false)
          setAutoCarousel(true)
        } else {
          setAlbumPaused(true)
        }
        return
      }
      const media = video.current
      if (media) {
        event.preventDefault()
        if (media.paused) void media.play().catch(() => undefined)
        else media.pause()
      }
      return
    }
    if (control && event.target instanceof HTMLMediaElement) return
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown' || (event.shiftKey && ['ArrowLeft', 'ArrowRight'].includes(event.key))) {
      const step = event.key === 'ArrowUp' || event.key === 'ArrowLeft' ? previous : next
      if (step) { event.preventDefault(); step() }
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      const forward = event.key === 'ArrowRight'
      const step = forward ? next : previous
      if (album || step) event.preventDefault()
      if (album) selectSlide(validIndex + (forward ? 1 : -1))
      else step?.()
    } else if (event.key.toLowerCase() === 'm') {
      const media = album ? audio.current : video.current
      if (media) media.muted = !media.muted
    } else if (event.key.toLowerCase() === 'f') {
      if (album) setZoom(!zoom)
      else toggleFullscreen(video.current)
    }
  })
  useEffect(() => {
    const callback = (event: KeyboardEvent) => keydown(event)
    window.addEventListener('keydown', callback)
    return () => window.removeEventListener('keydown', callback)
  }, [])
  function retry() {
    if ((work ?? summary)?.is_local_id || retryDisabled || !retryAccount) return
    void action.run(async () => {
      const job = await api.retryWork(workId, retryAccount.id)
      updateJob(job)
      refreshAfterJob()
      invalidate(`work:${workId}`)
      notify(`重试任务 #${job.id} 已入队`)
    })
  }
  async function handleInteraction(kind: 'like' | 'bookmark' | 'sync', nextValue?: boolean) {
    if (!work || interactionPending) return
    if (selectedAccount?.is_archived) {
      notify('当前所选账号已归档，请切换账号后操作。', 'warn')
      return
    }
    setInteractionPending(true)
    try {
      const result = kind === 'sync'
        ? await api.syncWorkInteraction(work.id, { account_id: selectedAccountId ?? null, direction: 'auto' })
        : await api.setWorkInteraction(work.id, {
            account_id: selectedAccountId ?? null,
            ...(kind === 'like' ? { liked: nextValue } : { bookmarked: nextValue }),
          })
      data.mutate((current) => current ? applyInteractionResult(current, result, selectedAccountId) : current)
      const toast = formatInteractionToast(kind, nextValue, result, accountMap, showAccountContext)
      notify(toast.text, toast.tone)
      invalidate(`work:${work.id}`, 'library', 'stats')
    } catch (error) {
      notify(error instanceof ApiError ? errorText(error.code, error.message) : '操作失败，请稍后重试。', 'danger')
    } finally {
      setInteractionPending(false)
    }
  }
  function openRaw(variant: RawVariant) {
    setRawRequest({ variant })
    setTechnicalVisited(true)
    setTab('technical')
    setRawOpen(true)
  }
  const content = <div ref={frame} className="detail-frame">
    <MediaStage summary={summary} work={work} index={validIndex} selectSlide={selectSlide} advanceSlide={advanceSlide}
      autoCarousel={autoCarousel} setAutoCarousel={setAutoCarousel} albumPaused={albumPaused} setAlbumPaused={setAlbumPaused}
      zoom={zoom} setZoom={setZoom}
      video={video} audio={audio} retry={retry} retryDisabled={retryDisabled} retrySelector={retrySelector} openRaw={() => openRaw('tombstone')} />
    <div className="inspector">
      <header className="inspector-header" id={heading}>
        <div className="row">
          {modal ? <>
            <button type="button" className="button small icon-button" onClick={previous} disabled={!previous} title="上一条作品 (↑)" aria-label="上一条作品"><ArrowUp size={16} /></button>
            <button type="button" className="button small icon-button" onClick={next} disabled={!next} title="下一条作品 (↓)" aria-label="下一条作品"><ArrowDown size={16} /></button>
            <small className="muted">{position ?? '作品详情'}</small>
          </> : <Link className="button small" to={withAccountParam('/', selectedAccountId)}><ArrowLeft size={15} />返回作品库</Link>}
        </div>
        <div className="row">
          {work?.media_assets.some((asset) => asset.role === 'video_primary' && asset.status === 'ready') && <FullscreenButton video={video} />}
          <ExternalWorkLink value={(work ?? summary)?.share_url ?? null} />
          {modal && <button type="button" className="button small icon-button" onClick={close} aria-label="关闭作品详情" title="关闭 (Esc)"><X size={19} /></button>}
        </div>
      </header>
      <div className="inspector-tabs">
        <div className="segmented" role="group" aria-label="作品详情视图">
          {(Object.entries(tabs) as [Tab, string][]).map(([key, label]) => <button type="button" key={key} onClick={() => selectTab(key)}
            className={key === tab ? 'selected' : ''} aria-pressed={key === tab}>{label}
            {key === 'technical' && work?.media_assets.some((item) => item.status === 'failed') && <i className="danger-dot" aria-label="有文件下载失败" />}
          </button>)}
        </div>
      </div>
      <div ref={inspector} className="inspector-body">
        <ErrorNotice error={data.error} retry={data.reload} />
        {!work && data.loading && <div className="stack" aria-busy="true">
          {summary && <p className="work-description">{summary.desc_text || summary.author_nickname}</p>}
          <div className="skeleton skeleton-line" /><div className="skeleton skeleton-line short" />
        </div>}
        {work && <>
          {tab === 'overview' && <Overview
            work={work}
            retry={retry}
            retryDisabled={retryDisabled}
            retrySelector={retrySelector}
            error={action.error}
            openImportRaw={() => openRaw('import_source')}
            interactionPending={interactionPending}
            onToggleLike={() => {
              const state = resolveInteractionState(work, work, selectedAccountId)
              void handleInteraction('like', !state.liked)
            }}
            onToggleBookmark={() => {
              const state = resolveInteractionState(work, work, selectedAccountId)
              void handleInteraction('bookmark', !state.bookmarked)
            }}
            onSyncInteraction={() => void handleInteraction('sync')}
          />}
          {technicalVisited && <div className="stack" hidden={tab !== 'technical'}>
            <ErrorNotice error={action.error} />
            <Technical work={work} retry={retry} retryDisabled={retryDisabled} retrySelector={retrySelector} />
            <Disclosure id={rawId} className="raw-snapshot" variant="surface" title="原始快照 JSON" open={rawOpen} onOpenChange={setRawOpen} lazy>
              <RawJson work={work} active={tab === 'technical' && rawOpen} request={rawRequest} />
            </Disclosure>
          </div>}
        </>}
      </div>
    </div>
  </div>
  return modal ? <Dialog className="detail-dialog" onClose={close} labelledBy={heading} onEscape={() => {
    if (!zoom) return false
    setZoom(false)
    return true
  }}>{content}</Dialog> : <section className="direct-detail">{content}</section>
}

export function WorkDetailModal(props: DetailProps) {
  return <DetailContent key={props.workId} {...props} modal />
}

export function WorkDetailPage() {
  const { workId: id } = useParams()
  const workId = positiveId(id)
  const navigate = useNavigate()
  const { selectedAccountId } = useVault()
  return workId ? <DetailContent key={workId} workId={workId} close={() => void navigate(withAccountParam('/', selectedAccountId))} />
    : <section className="page"><EmptyState title="作品编号无效" action={<Link className="button" to="/">返回作品库</Link>} /></section>
}

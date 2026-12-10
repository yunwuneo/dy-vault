import { ArrowDown, ArrowLeft, ArrowUp, X } from 'lucide-react'
import { useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api/client'
import type { RawVariant, WorkSummary } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { invalidate } from '../../stores/updates'
import { editing, positiveId } from '../../utils/safety'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { Dialog, EmptyState, ErrorNotice } from '../ui'
import { FullscreenButton, MediaStage, orderedSlides, toggleFullscreen } from './MediaStage'
import { RawJson } from './RawJson'
import { ExternalWorkLink, Overview, Technical } from './WorkInspector'

type DetailProps = {
  workId: number; summary?: WorkSummary; close: () => void; previous?: () => void; next?: () => void; position?: string
}
type Tab = 'overview' | 'technical' | 'raw'
const tabs: Record<Tab, string> = { overview: '概览', technical: '技术参数', raw: '原始 JSON' }

function DetailContent({ workId, summary, close, previous, next, position, modal = false }: DetailProps & { modal?: boolean }) {
  const { updateJob, notify } = useVault()
  const heading = useId()
  const data = useResource(String(workId), (signal) => api.work(workId, signal), `work:${workId}`)
  const work = data.data
  const action = useAction()
  const [tab, setTab] = useState<Tab>('overview')
  const [preferredRaw, setPreferredRaw] = useState<RawVariant>()
  const [index, setIndex] = useState(0)
  const [zoom, setZoom] = useState(false)
  const video = useRef<HTMLVideoElement>(null)
  const audio = useRef<HTMLAudioElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const slides = orderedSlides(work)
  const album = work?.work_type === 'image_album' || work?.work_type === 'live_album'
  const validIndex = Math.min(index, Math.max(0, slides.length - 1))
  function selectSlide(value: number) {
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
      const media = album ? audio.current : video.current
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
    if ((work ?? summary)?.is_local_id) return
    void action.run(async () => {
      const job = await api.retryWork(workId)
      updateJob(job)
      refreshAfterJob()
      invalidate(`work:${workId}`)
      notify(`重试任务 #${job.id} 已入队`)
    })
  }
  function openRaw(variant: RawVariant) {
    setPreferredRaw(variant)
    setTab('raw')
  }
  const content = <div ref={frame} className="detail-frame">
    <MediaStage summary={summary} work={work} index={validIndex} selectSlide={selectSlide} zoom={zoom} setZoom={setZoom}
      video={video} audio={audio} retry={retry} openRaw={() => openRaw('tombstone')} />
    <div className="inspector">
      <header className="inspector-header" id={heading}>
        <div className="row">
          {modal ? <>
            <button className="button small icon-button" onClick={previous} disabled={!previous} title="上一条作品 (↑)" aria-label="上一条作品"><ArrowUp size={16} /></button>
            <button className="button small icon-button" onClick={next} disabled={!next} title="下一条作品 (↓)" aria-label="下一条作品"><ArrowDown size={16} /></button>
            <small className="muted">{position ?? '作品详情'}</small>
          </> : <Link className="button small" to="/"><ArrowLeft size={15} />返回作品库</Link>}
        </div>
        <div className="row">
          {work?.media_assets.some((asset) => asset.role === 'video_primary' && asset.status === 'ready') && <FullscreenButton video={video} />}
          <ExternalWorkLink value={(work ?? summary)?.share_url ?? null} iconOnly />
          {modal && <button className="button small icon-button" onClick={close} aria-label="关闭作品详情" title="关闭 (Esc)"><X size={19} /></button>}
        </div>
      </header>
      <div className="inspector-tabs" role="group" aria-label="作品详情视图">
        {Object.entries(tabs).map(([key, label]) => <button key={key} onClick={() => { setPreferredRaw(undefined); setTab(key as Tab) }}
          className={key === tab ? 'selected' : ''} aria-pressed={key === tab}>{label}
          {key === 'technical' && work?.media_assets.some((item) => item.status === 'failed') && <i className="danger-dot" />}
        </button>)}
      </div>
      <div className="inspector-body">
        <ErrorNotice error={data.error} retry={data.reload} />
        {!work && data.loading && <div className="stack" aria-busy="true">
          {summary && <p className="work-description">{summary.desc_text || summary.author_nickname}</p>}
          <div className="skeleton skeleton-line" /><div className="skeleton skeleton-line short" />
        </div>}
        {work && <>
          {tab === 'overview' && <Overview work={work} retry={retry} retrying={action.pending} error={action.error} openImportRaw={() => openRaw('import_source')} />}
          {tab === 'technical' && <>
            <ErrorNotice error={action.error} /><Technical work={work} retry={retry} retrying={action.pending} />
          </>}
          <RawJson key={preferredRaw ?? 'default'} work={work} active={tab === 'raw'} preferred={preferredRaw} />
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
  return workId ? <DetailContent key={workId} workId={workId} close={() => void navigate('/')} />
    : <section className="page"><EmptyState title="作品编号无效" action={<Link className="button" to="/">返回作品库</Link>} /></section>
}

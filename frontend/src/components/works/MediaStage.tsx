import { ChevronLeft, ChevronRight, CircleDot, Download, FileVideo, Maximize2, Music2, Pause, Play, Volume2, VolumeX, ZoomIn, ZoomOut } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { PointerEvent, ReactNode, RefObject } from 'react'
import type { AssetView, WorkDetail, WorkSummary } from '../../api/types'
import { formatBitrate, formatBytes, formatDuration } from '../../utils/format'
import { archiveLabels, assetStatusLabels, formatCodecLabel, hevcCodecs, vvcCodecs } from '../../utils/labels'
import { mediaUrl } from '../../utils/safety'
import { MediaImage, Placeholder, WorkProgress } from '../ui'

const vvcMime = ['vvc1.1.L93.CQA', 'vvc1', 'vvi1']
const hevcMime = ['hvc1.1.6.L93.B0', 'hev1.1.6.L93.B0']
function decodePreflight(asset: AssetView) {
  const codec = asset.video_codec?.trim().toLowerCase() ?? ''
  const known: Record<string, string[]> = { av1: ['av01.0.08M.08'], vp9: ['vp09.00.10.08'] }
  const profiles = vvcCodecs.has(codec) ? vvcMime : asset.is_h265 || hevcCodecs.has(codec) ? hevcMime : known[codec]
  const mime = asset.mime_type?.split(';')[0]?.trim() || 'video/mp4'
  if (!profiles) return false
  const video = document.createElement('video')
  return !profiles.some((profile) => video.canPlayType(`${mime}; codecs="${profile}"`))
}

function VideoPlayer({ asset, cover, video }: { asset: AssetView; cover?: string; video: RefObject<HTMLVideoElement | null> }) {
  const [preflight, setPreflight] = useState(() => decodePreflight(asset))
  const [failed, setFailed] = useState(false)
  const url = mediaUrl(asset.stream_url)
  const download = mediaUrl(asset.download_url)
  const vvc = vvcCodecs.has(asset.video_codec?.trim().toLowerCase() ?? '')
  if (failed || preflight) return <div className="media-fallback">
    <MediaImage url={cover} className="stage-backdrop" />
    <div className="decode-card stack"><FileVideo size={27} />
      <h2>当前浏览器无法直接解码此视频编码</h2>
      <p>{vvc ? '这是 ByteVC2（VVC / H.266）视频。请下载原文件，使用支持 VVC 的 VLC、mpv 或 IINA 播放。'
        : '原始文件已保存在本地，可下载后使用系统播放器、VLC 或 IINA 播放。'}</p>
      <code>{[formatCodecLabel(asset.video_codec, asset.is_h265), asset.width && asset.height && `${asset.width}×${asset.height}`,
        asset.fps && `${asset.fps} fps`, asset.bitrate && formatBitrate(asset.bitrate),
        asset.gear_name, asset.file_size_bytes != null && formatBytes(asset.file_size_bytes)].filter(Boolean).join(' · ')}</code>
      <div className="row wrap">
        {download && <a className="button primary" href={download} download><Download size={16} />下载原文件</a>}
        {preflight && url && <button type="button" className="button stage-button" onClick={() => setPreflight(false)}>仍尝试浏览器播放</button>}
      </div>
    </div>
  </div>
  return <video ref={video} className="stage-video" controls playsInline preload="metadata" poster={cover} src={url}
    onError={(event) => { if (event.currentTarget.error?.code !== 1) setFailed(true) }}
    onLoadedMetadata={(event) => { if (event.currentTarget.videoWidth === 0 && (asset.width == null || asset.width > 0)) setFailed(true) }} />
}

export const orderedSlides = (work: WorkDetail | undefined) => work?.media_assets
  .filter((asset) => asset.role === 'image_slide').sort((a, b) => a.sort_order - b.sort_order) ?? []

function BgmAudio({ asset, title, audio, setPlaying }: {
  asset: AssetView; title: string; audio: RefObject<HTMLAudioElement | null>; setPlaying: (playing: boolean) => void
}) {
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [playing, setPlay] = useState(false)
  const [muted, setMuted] = useState(false)
  const [failure, setFailure] = useState(false)
  const url = mediaUrl(asset.download_url)
  function toggle() {
    if (audio.current?.paused) void audio.current.play().catch(() => setFailure(true))
    else audio.current?.pause()
  }
  return <div className="bgm-bar">
    <audio ref={audio} preload="metadata" loop src={mediaUrl(asset.stream_url)}
      onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
      onLoadedMetadata={(event) => setDuration(Number.isFinite(event.currentTarget.duration) ? event.currentTarget.duration : 0)}
      onPlay={() => { setPlay(true); setPlaying(true) }} onPause={() => { setPlay(false); setPlaying(false) }}
      onVolumeChange={(event) => setMuted(event.currentTarget.muted)} onError={() => setFailure(true)} />
    <button type="button" className="button icon-button stage-button" onClick={toggle} aria-label={playing ? '暂停背景音乐' : '播放背景音乐'}>
      {playing ? <Pause size={16} /> : <Play size={16} />}
    </button>
    <span className="bgm-title" title={title}><Music2 size={14} /><span className="truncate">{failure ? '背景音乐无法播放' : title}</span></span>
    <input type="range" min={0} max={duration || 1} step={0.1} value={Math.min(time, duration)} disabled={!duration}
      aria-label="背景音乐进度" onChange={(event) => { if (audio.current) audio.current.currentTime = Number(event.target.value) }} />
    <span className="mono">{formatDuration(time * 1000) || '00:00'} / {formatDuration(duration * 1000) || '—'}</span>
    <button type="button" className="button icon-button stage-button" aria-label={muted ? '取消静音' : '静音'} onClick={() => {
      if (audio.current) audio.current.muted = !muted
    }}>{muted ? <VolumeX size={16} /> : <Volume2 size={16} />}</button>
    {url && <a className="button icon-button stage-button" download href={url} aria-label="下载背景音乐" title="下载背景音乐"><Download size={16} /></a>}
  </div>
}

function AlbumSlide({ slide, live, zoom, setZoom, bgmPlaying }: {
  slide: AssetView; live?: AssetView; zoom: boolean; setZoom: (value: boolean) => void; bgmPlaying: boolean
}) {
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)
  const container = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const source = mediaUrl(slide.stream_url)
  const liveSource = mediaUrl(live?.stream_url)
  const liveDownload = mediaUrl(live?.download_url)
  const showLive = playing && liveSource && !failed
  useEffect(() => {
    const element = container.current
    if (!element || showLive || !source) return
    const wheel = (event: WheelEvent) => {
      if (!event.deltaY) return
      if (event.ctrlKey || !zoom) {
        event.preventDefault()
        setZoom(event.deltaY < 0)
      }
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [source, zoom, showLive, setZoom])
  function pan(event: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return
    const element = event.currentTarget
    const dx = drag.current.x - event.clientX
    const dy = drag.current.y - event.clientY
    if (!element.hasPointerCapture(event.pointerId)) {
      if (Math.hypot(dx, dy) < 4) return
      element.setPointerCapture(event.pointerId)
    }
    element.scrollLeft += dx
    element.scrollTop += dy
    drag.current = { x: event.clientX, y: event.clientY }
  }
  return <div className="album-slide">
    <div className="album-overlays">
      {live && <button type="button" className="button stage-button" disabled={!liveSource || failed} aria-pressed={Boolean(showLive)} onClick={() => {
        if (!playing && liveSource && decodePreflight(live)) { setFailed(true); return }
        setZoom(false)
        setPlaying(!playing)
      }}><CircleDot size={15} />{failed ? '实况无法播放' : liveSource ? '实况 LIVE' : `实况 · ${assetStatusLabels[live.status]}`}</button>}
      {failed && liveDownload && <a href={liveDownload} download className="button stage-button"><Download size={15} />下载实况原文件</a>}
      {source && !showLive && <button type="button" className="button icon-button stage-button" onClick={() => setZoom(!zoom)}
        aria-label={zoom ? '还原缩放' : '放大图片'} title={zoom ? '还原缩放' : '放大图片'}>
        {zoom ? <ZoomOut size={17} /> : <ZoomIn size={17} />}</button>}
    </div>
    {showLive ? <video className="stage-video" src={liveSource} autoPlay loop muted={bgmPlaying} playsInline
      onError={() => setFailed(true)} onLoadedMetadata={(event) => { if (event.currentTarget.videoWidth === 0 && (live?.width == null || live.width > 0)) setFailed(true) }} />
      : <div ref={container} className={`album-image-view ${zoom ? 'zoomed' : ''}`} onPointerDown={(event) => {
        if (!zoom || !source || event.button !== 0) return
        drag.current = { x: event.clientX, y: event.clientY }
      }} onPointerMove={pan} onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }}
        onPointerLeave={() => { drag.current = null }}>
        {source ? <button type="button" className="album-image-button" onClick={() => setZoom(!zoom)} aria-label={zoom ? '还原图片尺寸' : '放大当前图片'}>
          <MediaImage url={source} alt={`图集第 ${slide.sort_order} 张`} lazy={false}
            fallback={<Placeholder text="此图片无法读取" />} />
        </button> : <Placeholder text={`图片 · ${assetStatusLabels[slide.status]}`} />}
      </div>}
  </div>
}

export function MediaStage({ summary, work, index, selectSlide, zoom, setZoom, video, audio, openRaw, retry, retryDisabled, retrySelector }: {
  summary?: WorkSummary; work?: WorkDetail; index: number; selectSlide: (index: number) => void
  zoom: boolean; setZoom: (value: boolean) => void; video: RefObject<HTMLVideoElement | null>
  audio: RefObject<HTMLAudioElement | null>; openRaw: () => void; retry: () => void; retryDisabled: boolean; retrySelector?: ReactNode
}) {
  const [bgmPlaying, setBgmPlaying] = useState(false)
  const model = work ?? summary
  const assets = work?.media_assets ?? []
  const slides = orderedSlides(work)
  const current = slides[Math.min(index, slides.length - 1)]
  const live = new Map(assets.filter((item) => item.role === 'live_photo_video').map((item) => [item.sort_order, item]))
  const bgm = assets.find((item) => item.role === 'audio_bgm' && item.status === 'ready')
  const primary = assets.find((item) => item.role === 'video_primary')
  const cover = mediaUrl(model?.cover_origin_url) ?? mediaUrl(model?.cover_thumb_url)
  return <div className="media-stage">
    {current ? <>
      <div className="album-main">
        <AlbumSlide key={current.id} slide={current} live={live.get(current.sort_order)} zoom={zoom} setZoom={setZoom} bgmPlaying={bgmPlaying} />
        {slides.length > 1 && <>
          <button type="button" className="button icon-button stage-button stage-prev" aria-label="上一张" disabled={index <= 0}
            onClick={() => selectSlide(index - 1)}><ChevronLeft size={22} /></button>
          <button type="button" className="button icon-button stage-button stage-next" aria-label="下一张" disabled={index >= slides.length - 1}
            onClick={() => selectSlide(index + 1)}><ChevronRight size={22} /></button>
        </>}
      </div>
      <div className="thumbnails" aria-label="图集缩略图">
        {slides.map((slide, position) => <button type="button" key={slide.id} aria-current={slide.id === current.id ? 'true' : undefined}
          aria-label={`第 ${position + 1} 张${live.has(slide.sort_order) ? '，含实况' : ''}`} onClick={() => selectSlide(position)}>
          <MediaImage url={slide.stream_url} fallback={<Placeholder />} />{live.has(slide.sort_order) && <i />}
        </button>)}
      </div>
      {bgm && <BgmAudio asset={bgm} title={[model?.music_title, work?.music_author].filter(Boolean).join(' — ') || '背景音乐'}
        audio={audio} setPlaying={setBgmPlaying} />}
    </> : primary?.status === 'ready' && mediaUrl(primary.stream_url) ? <VideoPlayer
      key={JSON.stringify([primary.id, primary.video_codec, primary.is_h265, primary.mime_type, primary.stream_url])}
      asset={primary} cover={cover} video={video} />
      : <div className="media-fallback">
        <MediaImage url={cover} className="stage-backdrop" />
        {cover && !work ? <MediaImage url={cover} className="stage-preview" lazy={false} /> : <div className="decode-card stack">
          <FileVideo size={28} />
          <h2>{!model ? '正在读取作品' : model.is_stub || model.archive_status === 'metadata_only'
            ? '仅元数据存根' : primary ? assetStatusLabels[primary.status] : archiveLabels[model.archive_status]}</h2>
          {primary?.last_error && <p>{primary.last_error}</p>}
          {model && ['pending', 'downloading'].includes(model.archive_status) && <WorkProgress id={model.id} />}
          {model?.has_raw_tombstone && <button type="button" className="button stage-button" onClick={openRaw}>查看失效存根 JSON</button>}
          {primary?.status === 'failed' && !model?.is_local_id && <div className="row wrap">
            {retrySelector}<button className="button stage-button" type="button" onClick={retry} disabled={retryDisabled}>重试下载</button>
          </div>}
        </div>}
      </div>}
  </div>
}

export function toggleFullscreen(element: HTMLVideoElement | null) {
  if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined)
  else if (element?.requestFullscreen) void element.requestFullscreen().catch(() => undefined)
  else if (element && 'webkitEnterFullscreen' in element && typeof element.webkitEnterFullscreen === 'function') element.webkitEnterFullscreen()
}

export function FullscreenButton({ video }: { video: RefObject<HTMLVideoElement | null> }) {
  return <button type="button" className="button icon-button" aria-label="全屏播放" title="全屏播放 (F)" onClick={() => toggleFullscreen(video.current)}>
    <Maximize2 size={16} />
  </button>
}

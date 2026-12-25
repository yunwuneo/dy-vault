import { Archive, ArrowLeft, ArrowRight, Check, Copy, FolderOpen, ShieldCheck, X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError } from '../api/client'
import { errorText } from '../utils/labels'
import type { Tone } from '../utils/labels'
import { formatBytes, formatNumber, formatTime, isoDate, shortHash } from '../utils/format'
import { creatorAvatarUrl, mediaUrl } from '../utils/safety'
import { useWorkProgress } from '../stores/downloadProgressStore'
import { Disclosure } from './Disclosure'

export function Brand({ version, compact = false }: { version?: string; compact?: boolean }) {
  return <div className={`brand ${compact ? 'brand-compact' : ''}`}>
    <span className="brand-mark"><ShieldCheck size={22} /></span>
    {!compact && <><strong>dy-vault</strong>{version && <small>v{version}</small>}</>}
  </div>
}

export function Pill({ tone = 'neutral', dot = false, children, title, className = '' }: {
  tone?: Tone; dot?: boolean; children: ReactNode; title?: string; className?: string
}) {
  return <span className={`pill tone-${tone} ${className}`} title={title}>{dot && <i className="status-dot" />}{children}</span>
}

export function Time({ value, mode = 'full', fallback = '—' }: {
  value?: string | null; mode?: 'date' | 'short' | 'relative' | 'full'; fallback?: string
}) {
  const iso = value ? isoDate(value) : null
  return value && iso ? <time className="tabular-nums" dateTime={iso}
    title={`${formatTime(value, 'full')} · ${iso}`}>{formatTime(value, mode)}</time> : <>{fallback}</>
}

export function Bytes({ value }: { value?: number | null }) {
  return <span className="tabular-nums" title={value == null ? undefined : `${formatNumber(value)} bytes`}>{formatBytes(value)}</span>
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="empty-state"><span className="empty-icon"><FolderOpen size={25} /></span>
    <h2>{title}</h2>{children && <div className="muted">{children}</div>}{action}
  </div>
}

export function ErrorNotice({ error, retry, children, formatError = errorText }: {
  error: unknown; retry?: () => void; children?: ReactNode; formatError?: (code: string, fallback: string) => string
}) {
  if (!error) return null
  const message = error instanceof ApiError
    ? formatError(error.code, /\p{Script=Han}/u.test(error.message) ? error.message : `请求失败（HTTP ${error.status}），请稍后重试。`)
    : '无法连接服务，请稍后重试。'
  const detail = error instanceof ApiError && error.message !== message ? error.message : ''
  return <div className="notice tone-danger error-notice">
    <div role="alert">{message}</div>
    {children}{retry && <button type="button" className="button small" onClick={retry}>重试</button>}
    {error instanceof ApiError && (error.code || detail) && <Disclosure key={error.code} title="详情" variant="inline" className="error-details" lazy>
      {error.code && <div className="row wrap"><small className="mono error-code">错误码：{error.code}</small>
        <CopyButton value={error.code} label="复制错误码" iconOnly /></div>}
      {detail && <p className="break-text">{detail}</p>}
    </Disclosure>}
  </div>
}

export function CopyButton({ value, label = '复制', iconOnly = false, sensitive = false }: {
  value: string; label?: string; iconOnly?: boolean; sensitive?: boolean
}) {
  const [state, setState] = useState<'ready' | 'copied' | 'failed'>('ready')
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  const copy = async () => {
    clearTimeout(timer.current)
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(value)
      else {
        // LAN HTTP origins can lack the asynchronous clipboard API.
        const field = document.createElement('textarea')
        field.value = value
        field.setAttribute('readonly', '')
        field.style.cssText = 'position:fixed;opacity:0;pointer-events:none'
        const root = document.activeElement?.closest('dialog') ?? document.body
        const active = document.activeElement
        root.append(field)
        field.select()
        try {
          if (!document.execCommand('copy')) throw new Error('Clipboard unavailable')
        } finally {
          field.value = ''
          field.remove()
          if (active instanceof HTMLElement) active.focus()
        }
      }
      setState('copied')
    } catch {
      setState('failed')
    }
    timer.current = setTimeout(() => setState('ready'), 1500)
  }
  const text = state === 'copied' ? '已复制' : state === 'failed' ? (sensitive ? '请手动选中密钥复制' : '复制失败') : label
  return <button type="button" className={`button small ${iconOnly ? 'icon-button' : ''}`} title={text} aria-label={text} onClick={() => void copy()}>
    {state === 'copied' ? <Check size={14} /> : <Copy size={14} />}{!iconOnly && text}
  </button>
}

export function CopyValue({ value, hash, label = '复制' }: { value: string | null; hash?: boolean; label?: string }) {
  return value ? <span className="copy-value"><code title={value}>{hash ? shortHash(value) : value}</code>
    <CopyButton value={value} label={label} iconOnly /></span> : <>—</>
}

function ImageWithFallback({ src, fallback, className = '', alt = '', lazy = true }: {
  src?: string; fallback: ReactNode; className?: string; alt?: string; lazy?: boolean
}) {
  const [failed, setFailed] = useState(false)
  return src && !failed
    ? <img src={src} alt={alt} className={className} loading={lazy ? 'lazy' : 'eager'} referrerPolicy="no-referrer" decoding="async" onError={() => setFailed(true)} />
    : fallback
}

export function MediaImage({ url, fallback = null, className, alt, lazy }: {
  url?: string | null; fallback?: ReactNode; className?: string; alt?: string; lazy?: boolean
}) {
  const src = mediaUrl(url)
  return <ImageWithFallback key={src} {...{ src, fallback, className, alt, lazy }} />
}

export function Avatar({ url, name, large = false, size, preview = false }: {
  url?: string | null; name: string; large?: boolean; size?: number; preview?: boolean
}) {
  const src = mediaUrl(url) ?? (preview ? creatorAvatarUrl(url) : undefined)
  return <span aria-hidden="true" className={`avatar ${large ? 'avatar-large' : ''} ${size ? `avatar-${size}` : ''}`}>
    <ImageWithFallback key={src} src={src} alt="" fallback={Array.from(name.trim())[0] ?? '·'} />
  </span>
}

export function Dialog({ title, children, onClose, className = '', dismissible = true, onEscape, labelledBy }: {
  title?: string; children: ReactNode; onClose: () => void; className?: string; dismissible?: boolean;
  onEscape?: () => boolean; labelledBy?: string
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useId()
  useEffect(() => {
    const element = dialog.current
    if (!element) return
    const previous = document.activeElement
    element.showModal()
    return () => {
      element.close()
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true })
    }
  }, [])
  return <dialog ref={dialog} className={`dialog ${className}`} aria-labelledby={title ? heading : labelledBy}
    onCancel={(event) => {
      event.preventDefault()
      if (onEscape?.()) return
      if (dismissible) onClose()
    }}
    onClick={(event) => { if (dismissible && event.target === event.currentTarget) onClose() }}>
    <div className="dialog-inner">
      {title && <header className="dialog-header"><h2 id={heading}>{title}</h2>
        {dismissible && <button type="button" className="button icon-button" title="关闭" aria-label="关闭" onClick={onClose}><X size={18} /></button>}
      </header>}
      {children}
    </div>
  </dialog>
}

export function Pagination({ page, pageSize, total, onPage, onSize, sizes = [24, 48, 96] }: {
  page: number; pageSize: number; total: number; onPage: (page: number) => void; onSize?: (size: number) => void; sizes?: number[]
}) {
  const last = Math.max(1, Math.ceil(total / pageSize))
  if (!total) return null
  const pages = [...new Set([1, page - 1, page, page + 1, last])].filter((value) => value > 0 && value <= last).sort((a, b) => a - b)
  return <nav className="pagination" aria-label="分页">
    <span>共 {formatNumber(total)} 条 · 第 {formatNumber(Math.min((page - 1) * pageSize + 1, total))}–{formatNumber(Math.min(page * pageSize, total))} 条</span>
    <div className="row">
      <button type="button" className="button small" onClick={() => onPage(page - 1)} disabled={page <= 1} aria-label="上一页"><ArrowLeft size={14} /></button>
      {pages.map((value, index) => <span className="row" key={value}>
        {index > 0 && value - (pages[index - 1] ?? value) > 1 && <span>…</span>}
        <button type="button" className={`button small ${value === page ? 'selected' : ''}`} aria-current={value === page ? 'page' : undefined}
          onClick={() => onPage(value)}>{value}</button>
      </span>)}
      <button type="button" className="button small" onClick={() => onPage(page + 1)} disabled={page >= last} aria-label="下一页"><ArrowRight size={14} /></button>
    </div>
    {onSize && <select aria-label="每页数量" value={pageSize} onChange={(e) => onSize(Number(e.target.value))}>
      {[...new Set([...sizes, pageSize])].sort((a, b) => a - b).map((size) => <option key={size} value={size}>每页 {size} 条</option>)}
    </select>}
  </nav>
}

export function ProgressBar({ value, label = '下载进度' }: { value: number | null; label?: string }) {
  const ratio = value === null ? null : Math.min(1, Math.max(0, value))
  return <div className={`progress-bar ${ratio === null ? 'progress-unknown' : ''}`} role="progressbar" aria-label={label}
    aria-valuenow={ratio === null ? undefined : Math.round(ratio * 100)}>
    <span style={ratio === null ? undefined : { transform: `scaleX(${ratio})` }} />
  </div>
}

export function WorkProgress({ id, compact = false }: { id: number; compact?: boolean }) {
  const value = useWorkProgress(id)
  if (!value) return null
  return <div className={compact ? 'cover-progress' : 'work-progress'}>
    <ProgressBar value={value.bytes_total ? value.bytes_downloaded / value.bytes_total : null} />
    {!compact && <span><Bytes value={value.bytes_downloaded} /> / <Bytes value={value.bytes_total} />
      {value.bytesPerSec !== null && <> · {formatBytes(value.bytesPerSec)}/s</>}</span>}
  </div>
}

export function SkeletonGrid({ collections = false, variant }: { collections?: boolean; variant?: 'creators' }) {
  if (variant === 'creators') return <div className="creator-grid" aria-label="正在加载博主" aria-busy="true">
    {Array.from({ length: 8 }, (_, index) => <div className="skeleton-card" key={index}>
      <div className="skeleton creator-strip" /><div className="skeleton creator-skeleton-avatar" />
      <div className="skeleton skeleton-line" /><div className="skeleton skeleton-line short" /><div className="skeleton skeleton-line" />
    </div>)}
  </div>
  return <div className={collections ? 'collection-grid' : 'work-grid'} aria-label="正在加载" aria-busy="true">
    {Array.from({ length: collections ? 8 : 12 }, (_, index) => collections
      ? <div className="skeleton-card" key={index}>
        <div className="skeleton square" />
        <div className="skeleton skeleton-line" /><div className="skeleton skeleton-line short" />
      </div>
      : <div className="skeleton work-tile-skeleton" key={index} />)}
  </div>
}

export const Placeholder = ({ text, collection }: { text?: string; collection?: boolean }) =>
  <div className="placeholder">{collection ? <FolderOpen size={27} /> : <Archive size={27} />}{text && <small>{text}</small>}</div>

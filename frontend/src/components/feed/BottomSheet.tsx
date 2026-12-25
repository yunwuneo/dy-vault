import { X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, ReactNode } from 'react'

export function BottomSheet({
  open,
  onClose,
  header,
  ariaLabel = '面板',
  children,
}: {
  open: boolean
  onClose: () => void
  header?: ReactNode
  ariaLabel?: string
  children: ReactNode
}) {
  const [rendered, setRendered] = useState(open)
  const [closing, setClosing] = useState(false)
  const [prevOpen, setPrevOpen] = useState(open)
  const [dragY, setDragY] = useState(0)
  const [dragging, setDragging] = useState(false)
  const dragRef = useRef<{ startY: number; startTime: number } | null>(null)
  const panelRef = useRef<HTMLElement>(null)
  const previousFocusRef = useRef<Element | null>(null)

  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setRendered(true)
      setClosing(false)
      setDragY(0)
      setDragging(false)
    } else if (rendered) {
      setClosing(true)
    }
  }

  useEffect(() => {
    if (!closing) return
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    const timer = setTimeout(() => {
      setRendered(false)
      setClosing(false)
      setDragY(0)
    }, reduced ? 0 : 240)
    return () => clearTimeout(timer)
  }, [closing])

  useEffect(() => {
    if (!open) {
      const prev = previousFocusRef.current
      previousFocusRef.current = null
      if (prev instanceof HTMLElement && prev.isConnected) {
        prev.focus({ preventScroll: true })
      }
      return
    }
    previousFocusRef.current = document.activeElement
    const raf = requestAnimationFrame(() => {
      panelRef.current?.focus({ preventScroll: true })
    })
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('keydown', onKey, true)
    }
  }, [open, onClose])

  if (!rendered) return null

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement | HTMLElement>) {
    if (event.button !== 0 || matchMedia('(min-width: 1024px)').matches) return
    if (event.target instanceof Element && event.target.closest('button, a, input, select, textarea')) return
    dragRef.current = { startY: event.clientY, startTime: performance.now() }
    setDragging(true)
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement | HTMLElement>) {
    if (!dragRef.current) return
    setDragY(Math.max(0, event.clientY - dragRef.current.startY))
  }

  function onPointerEnd(event: ReactPointerEvent<HTMLDivElement | HTMLElement>) {
    const start = dragRef.current
    if (!start) return
    dragRef.current = null
    setDragging(false)
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
    const dy = Math.max(0, event.clientY - start.startY)
    const elapsed = Math.max(1, performance.now() - start.startTime)
    const velocity = dy / elapsed
    if (dy > 110 || (velocity > 0.65 && dy > 36)) {
      setDragY(dy)
      onClose()
    } else {
      setDragY(0)
    }
  }

  const inlineStyle = closing
    ? undefined
    : dragY > 0
      ? { transform: `translateY(${dragY}px)` }
      : !dragging
        ? { transition: 'transform 260ms var(--ease-sheet)' }
        : undefined

  return (
    <>
      <div
        className="sheet-backdrop"
        data-closing={closing ? 'true' : undefined}
        onClick={(event) => {
          event.stopPropagation()
          onClose()
        }}
        aria-hidden="true"
      />
      <aside
        ref={panelRef}
        tabIndex={-1}
        className="sheet-panel"
        role="dialog"
        aria-modal="true"
        aria-label={ariaLabel}
        data-closing={closing ? 'true' : undefined}
        data-dragging={dragging ? 'true' : undefined}
        style={inlineStyle}
        onClick={(event) => event.stopPropagation()}
      >
        <div
          className="sheet-grabber-zone"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerEnd}
          onPointerCancel={onPointerEnd}
          aria-hidden="true"
        >
          <span className="sheet-grabber" />
        </div>
        <header
          className="sheet-header"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerEnd}
          onPointerCancel={onPointerEnd}
        >
          <div className="grow">{header}</div>
          <button type="button" className="button icon-button flat small" aria-label="关闭面板" onClick={onClose}>
            <X size={18} />
          </button>
        </header>
        <div className="sheet-body">{children}</div>
      </aside>
    </>
  )
}

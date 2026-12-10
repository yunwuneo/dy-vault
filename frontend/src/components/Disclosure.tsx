import { ChevronRight } from 'lucide-react'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'

interface DisclosureProps {
  title: ReactNode
  meta?: ReactNode
  icon?: ReactNode
  defaultOpen?: boolean
  open?: boolean
  onOpenChange?: (open: boolean) => void
  variant?: 'surface' | 'subtle' | 'ghost' | 'panel' | 'inline'
  tone?: 'neutral' | 'warn' | 'danger'
  lazy?: boolean
  id?: string
  className?: string
  children: ReactNode
}

export function Disclosure({ title, meta, icon, defaultOpen = false, open, onOpenChange,
  variant = 'surface', tone = 'neutral', lazy = false, id, className = '', children }: DisclosureProps) {
  const generatedId = useId()
  const [internalOpen, setInternalOpen] = useState(defaultOpen)
  const isOpen = open ?? internalOpen
  const [opened, setOpened] = useState(isOpen)
  if (isOpen && !opened) setOpened(true)
  const panelId = `${id ?? generatedId}-panel`
  return <div id={id} className={`disclosure disclosure-${variant} tone-${tone} ${className}`} data-open={isOpen}>
    <button className="disclosure-trigger" type="button" aria-expanded={isOpen} aria-controls={panelId} onClick={() => {
      if (open === undefined) setInternalOpen(!isOpen)
      onOpenChange?.(!isOpen)
    }}>
      <ChevronRight size={14} className="disclosure-chevron" aria-hidden="true" />
      {icon}<span>{title}</span>{meta != null && <span className="disclosure-meta">{meta}</span>}
    </button>
    <div id={panelId} className="disclosure-content-grid" aria-hidden={!isOpen} inert={!isOpen ? true : undefined}>
      <div className="disclosure-content">{(!lazy || opened || isOpen) && children}</div>
    </div>
  </div>
}

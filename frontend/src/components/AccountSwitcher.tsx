import { ChevronDown, Plus, Settings, Users } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { FocusEvent, KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation } from 'react-router-dom'
import { useAccountScope } from '../hooks/useAccountScope'
import { accountLabel, accountSettingsLink, isAccountAlert } from '../utils/accounts'
import { accountLabels, statusTone } from '../utils/labels'
import { AccountBadge } from './AccountBadge'
import { useVault } from './Layout/VaultProvider'

export function AccountSwitcher({ collapsed, inline, close, confirmLeaveImport }: {
  collapsed?: boolean; inline?: boolean; close?: () => void; confirmLeaveImport: () => boolean
}) {
  const { allAccounts, nonArchivedAccounts, archivedAccounts, activeAccounts } = useVault()
  const { selectedAccount, selectedAccountId, setAccountScope } = useAccountScope()
  const location = useLocation()
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const id = useId()
  const [openFor, setOpenFor] = useState<string>()
  const [position, setPosition] = useState({ left: 0, top: 0 })
  const [query, setQuery] = useState('')
  const [archiveExpanded, setArchiveExpanded] = useState<boolean>()
  const archivedOpen = archiveExpanded ?? Boolean(query.trim() || selectedAccount?.is_archived || nonArchivedAccounts.length === 0)
  const open = openFor === location.key
  const abnormal = nonArchivedAccounts.filter(({ auth_status }) => isAccountAlert(auth_status)).length
  const name = selectedAccount ? accountLabel(selectedAccount) : selectedAccountId === undefined ? '全部账号' : `账号 #${selectedAccountId}`
  function closeSwitcher() {
    setOpenFor(undefined)
    close?.()
  }
  function change(id?: number) {
    if (!confirmLeaveImport()) return
    setAccountScope(id)
    closeSwitcher()
  }
  function show() {
    const rect = trigger.current?.getBoundingClientRect()
    if (rect) setPosition({
      left: collapsed ? 72 : rect.left,
      top: Math.max(8, Math.min(collapsed ? rect.top : rect.bottom + 6, window.innerHeight - Math.min(500, window.innerHeight * 0.65) - 8)),
    })
    setQuery('')
    setArchiveExpanded(undefined)
    setOpenFor(location.key)
  }
  function options() {
    return Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[data-scope-option]') ?? [])
  }
  function onBlur(event: FocusEvent<HTMLElement>) {
    if (event.relatedTarget !== trigger.current && !panel.current?.contains(event.relatedTarget)) setOpenFor(undefined)
  }
  function onKeys(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      setOpenFor(undefined)
      trigger.current?.focus()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const list = options()
      const current = list.indexOf(document.activeElement as HTMLButtonElement)
      const index = current < 0 ? (event.key === 'ArrowDown' ? 0 : list.length - 1)
        : (current + (event.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length
      list[index]?.focus()
    }
  }

  useEffect(() => {
    if (!open || inline) return
    const dismiss = () => setOpenFor(undefined)
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !panel.current?.contains(event.target) && !trigger.current?.contains(event.target)) dismiss()
    }
    const scroll = (event: Event) => {
      if (!(event.target instanceof Node) || !panel.current?.contains(event.target)) dismiss()
    }
    window.addEventListener('resize', dismiss)
    window.addEventListener('scroll', scroll, true)
    document.addEventListener('pointerdown', outside)
    return () => {
      window.removeEventListener('resize', dismiss)
      window.removeEventListener('scroll', scroll, true)
      document.removeEventListener('pointerdown', outside)
    }
  }, [inline, open])

  function matches(account: (typeof allAccounts)[number]) {
    return `${accountLabel(account)} ${account.nickname ?? ''}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())
  }
  function option(account: (typeof allAccounts)[number]) {
    return <div className="account-option" key={account.id}>
      <button data-scope-option type="button" className={`button flat ${selectedAccountId === account.id ? 'selected' : ''}`}
        aria-pressed={selectedAccountId === account.id} onClick={() => change(account.id)}>
        <AccountBadge account={account} size="sm" label />
        {!account.is_archived && account.auth_status !== 'active' && <span className={`status-dot tone-${statusTone(account.auth_status)}`} title={accountLabels[account.auth_status]} />}
      </button>
      {!account.is_archived && isAccountAlert(account.auth_status) &&
        <Link className="button flat small" to={accountSettingsLink(account.id)} onClick={closeSwitcher}>处理</Link>}
    </div>
  }

  const matchingAccounts = nonArchivedAccounts.filter(matches)
  const matchingArchived = archivedAccounts.filter(matches)
  const content = <div ref={panel} id={id} className={inline ? 'account-switcher-inline' : 'popover-panel account-switcher-panel'}
    style={inline ? undefined : position} onKeyDown={onKeys} onBlur={onBlur}>
    {allAccounts.length >= 6 && <input type="search" aria-label="筛选账号" placeholder="筛选账号…" value={query} onChange={(event) => { setQuery(event.target.value); setArchiveExpanded(undefined) }} />}
    <button type="button" data-scope-option className={`button flat ${selectedAccountId === undefined ? 'selected' : ''}`}
      aria-pressed={selectedAccountId === undefined} onClick={() => change()}><Users size={16} /> 全部账号</button>
    {matchingAccounts.map(option)}
    {matchingArchived.length > 0 && <div className="inline-details">
      <button type="button" className="button flat small" aria-expanded={archivedOpen} onClick={() => setArchiveExpanded(!archivedOpen)}>
        <ChevronDown size={14} />已归档账号 ({matchingArchived.length})
      </button>
      {archivedOpen && matchingArchived.map(option)}
    </div>}
    {query.trim() && !matchingAccounts.length && !matchingArchived.length && <p className="muted" role="status">没有匹配的账号。</p>}
    <div className="account-switcher-links">
      <Link to="/settings?action=new-account" className="button flat small" onClick={closeSwitcher}><Plus size={14} />新增账号</Link>
      <Link to="/settings#account" className="button flat small" onClick={closeSwitcher}><Settings size={14} />管理全部账号</Link>
    </div>
  </div>

  return <div className={`account-switcher${collapsed ? ' compact' : ''}`}>
    <button ref={trigger} type="button" className={`account-switcher-trigger button ${selectedAccountId ? 'selected' : ''}`}
      title={name} aria-label={`账号视角，${name}`} aria-haspopup="true" aria-expanded={open} aria-controls={open ? id : undefined} onBlur={open ? onBlur : undefined}
      onClick={(event) => {
        if (open) setOpenFor(undefined)
        else {
          show()
          if (!inline || event.detail === 0) requestAnimationFrame(() => {
            const initial = panel.current?.querySelector<HTMLElement>('input, [data-scope-option][aria-pressed="true"]') ?? options()[0]
            initial?.focus({ preventScroll: true })
          })
        }
      }}
      onKeyDown={(event) => {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || (open && event.key === 'Escape')) {
          if (open) onKeys(event)
          else {
            event.preventDefault()
            show()
            const last = event.key === 'ArrowUp'
            requestAnimationFrame(() => options().at(last ? -1 : 0)?.focus())
          }
        }
      }}>
      {selectedAccount ? <AccountBadge account={selectedAccount} size="md" /> : <Users size={18} />}
      {!collapsed && <><span className="stack tight truncate"><strong className="truncate">{name}</strong>
        <small>{selectedAccount ? selectedAccount.is_archived ? '已归档' : accountLabels[selectedAccount.auth_status]
          : `${activeAccounts.length} 正常 · ${abnormal} 异常`}</small></span><ChevronDown size={14} /></>}
      {collapsed && !selectedAccount && abnormal > 0 && <span className="status-dot tone-warn" />}
    </button>
    {open && (inline ? content : createPortal(content, document.body))}
  </div>
}

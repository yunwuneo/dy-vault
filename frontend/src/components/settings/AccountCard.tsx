import { ChevronDown, Ellipsis, KeyRound, Moon, Pause, Play } from 'lucide-react'
import { useRef } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { AccountView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useCountdown } from '../../hooks/useCountdown'
import { isAccountAlert, withAccountParam } from '../../utils/accounts'
import { accountLabels, syncCursorLabel, statusTone } from '../../utils/labels'
import { formatNumber } from '../../utils/format'
import { formatQuietEndsAt, formatQuietSummary, formatUtcOffset } from '../../utils/quietHours'
import { AccountBadge } from '../AccountBadge'
import { useVault } from '../Layout/VaultProvider'
import { Disclosure } from '../Disclosure'
import { CopyValue, ErrorNotice, Time } from '../ui'
import { ProbeButton } from './ProbeButton'
import { AccountPolicyForm } from './SettingsForms'

const recommended = ['sessionid', 'sessionid_ss', 'ttwid', 'uifid', 'msToken']

export function AccountCard({ account, expanded, toggle, highlighted, importCookie, archive, remove }: {
  account: AccountView; expanded: boolean; toggle: () => void; highlighted: boolean
  importCookie: () => void; archive: () => void; remove: () => void
}) {
  const { updateAccount, notify, probePendingIds } = useVault()
  const action = useAction()
  const menu = useRef<HTMLDetailsElement>(null)
  const { credentials_meta: meta, auth_status: status, auth_status_reason: reason } = account
  const decryptFailed = /invalidtag|decrypt/i.test(reason ?? '')
  const credentials = Boolean(account.credentials_updated_at)
  const missing = new Set(meta.missing_recommended_keys.map((key) => key.toLowerCase()))
  const present = new Set(meta.present_keys.map((key) => key.toLowerCase()))
  const incomplete = recommended.filter((key) => !present.has(key.toLowerCase()) || missing.has(key.toLowerCase()))
  const openDiagnostics = isAccountAlert(status) && incomplete.length > 0
  const cooldown = useCountdown(Date.parse(account.cooldown_until ?? '') || 0)
  const disabled = action.pending || probePendingIds.has(account.id)
  const bodyId = `account-body-${account.id}`
  const showQuietSleeping = status === 'active' && account.sync_enabled && account.quiet_hours_active
  const showQuietConfigured = status === 'active' && account.sync_enabled && account.quiet_hours_enabled && account.quiet_hours.length > 0 && !account.quiet_hours_active
  const ends = formatQuietEndsAt(account.quiet_hours_until)
  const quietTitle = `休眠时区 ${formatUtcOffset(account.quiet_hours_tz_offset_minutes)}${ends ? ` · 本地结束时间 ${ends.full}` : ''}`
  function changeState(command: 'pause' | 'resume') {
    void action.run(async () => {
      const result = await api.accountAction(account.id, command)
      updateAccount(result)
      if (command === 'pause') notify('同步已手动暂停')
      else notify(`恢复结果 · ${accountLabels[result.auth_status]}`, result.auth_status === 'active' ? 'ok' : 'warn')
    })
  }
  function closeMenu() { if (menu.current) menu.current.open = false }

  return <article id={`account-${account.id}`} className={`account-card${highlighted ? ' account-highlight' : ''}`}>
    <div className="account-card-header">
      <button className="button flat account-card-toggle" type="button" aria-expanded={expanded} aria-controls={bodyId}
        onClick={toggle}>
        <ChevronDown size={16} className={expanded ? 'chevron-open' : ''} />
        <span className="stack tight account-card-name">
          <span className="row wrap"><AccountBadge account={account} size="md" label />
            <small className={`row account-state tone-${statusTone(status)}`}><i className="status-dot" aria-hidden="true" />{accountLabels[status]}</small>
            {showQuietSleeping && <small className="pill tone-neutral quiet-sleep-pill" title={quietTitle}><Moon size={11} aria-hidden="true" />闲时休眠中{ends ? ` · 至 ${ends.time}` : ''}</small>}
          </span>
          {!expanded && <small className="subtle truncate">{formatNumber(account.works_count)} 个作品 · <Time value={account.last_health_check_at} mode="relative" fallback="尚未探测" />{showQuietConfigured && ` · ${formatQuietSummary(account.quiet_hours)}`}</small>}
        </span>
      </button>
      <div className="row wrap">
        <div className="row wrap">
          <button className="button small" type="button" onClick={importCookie} disabled={disabled}>
            <KeyRound size={14} />{credentials ? '更新 Cookie' : '导入 Cookie'}
          </button>
          {credentials && status !== 'active' && status !== 'unconfigured' && <button type="button" className="button primary small"
            onClick={() => changeState('resume')} disabled={disabled || cooldown > 0}><Play size={14} />验证并恢复</button>}
        </div>
        <details ref={menu} className="popover" onKeyDown={(event) => {
          if (event.key !== 'Escape' || !event.currentTarget.open) return
          event.preventDefault()
          event.stopPropagation()
          closeMenu()
          event.currentTarget.querySelector('summary')?.focus()
        }}>
          <summary className="button small icon-button" aria-label="更多账号操作" title="更多账号操作"><Ellipsis size={17} /></summary>
          <div className="popover-panel">
            <ProbeButton account={account} compact disabled={action.pending} />
            {status === 'active' && <button type="button" className="button flat small" disabled={disabled}
              onClick={() => { closeMenu(); menu.current?.querySelector('summary')?.focus(); changeState('pause') }}><Pause size={14} />暂停</button>}
            <Link className="button flat small" to={withAccountParam('/', account.id)} onClick={closeMenu}>浏览作品</Link>
            <Link className="button flat small" to={withAccountParam('/jobs', account.id)} onClick={closeMenu}>去任务台</Link>
            <button type="button" className="button flat small" onClick={() => { closeMenu(); archive() }}>停用归档</button>
            <button type="button" className="button flat small" onClick={() => { closeMenu(); remove() }}>彻底删除</button>
          </div>
        </details>
      </div>
    </div>
    {action.error !== undefined && <div className="account-card-feedback"><ErrorNotice error={action.error} /></div>}
    <div id={bodyId} className="account-card-body stack" hidden={!expanded}>
      <dl className="facts account-facts">
        <div><dt>抖音昵称</dt><dd>{account.nickname || '—'}</dd></div>
        <div><dt>最近探测</dt><dd><Time value={account.last_health_check_at} fallback="尚未探测" /></dd></div>
        <div><dt>凭据状态</dt><dd>
          {incomplete.length ? <span className="text-warn">缺 {incomplete.length} 项推荐键</span> : '完整 (5/5)'}
          {account.credentials_updated_at && <small className="subtle"> · 更新于 <Time value={account.credentials_updated_at} mode="relative" /></small>}
        </dd></div>
      </dl>
      {showQuietSleeping && <p className="notice tone-neutral quiet-sleep-notice"><Moon size={14} aria-hidden="true" />
        <span>当前处于闲时休眠中，自动定时同步与下载重试将暂停{ends ? <>至 <strong className="mono" title={ends.full}>{ends.time}</strong></> : ''}；手动触发同步不受影响。</span>
      </p>}
      {cooldown > 0 && <p className="notice tone-warn">请求冷却至 <Time value={account.cooldown_until} />。</p>}
      {status === 'verification_required' && <p className="text-warn">请在抖音完成人工验证，再点击「验证并恢复」。</p>}
      {decryptFailed && <p className="text-warn">无法解密凭据，请重新导入 Cookie。</p>}
      <Disclosure key={String(openDiagnostics)} variant="surface" title="凭据诊断与同步游标" defaultOpen={openDiagnostics} lazy>
        <div className="stack">
          <dl className="facts">
            <div><dt>sec_uid</dt><dd><CopyValue value={account.sec_uid} label="复制 sec_uid" /></dd></div>
            <div><dt>凭据指纹</dt><dd><code>{meta.fingerprint_sha256_8 ?? '—'}</code></dd></div>
            <div><dt>Cookie 数量</dt><dd>{formatNumber(meta.cookie_count)}</dd></div>
            {reason && <div><dt>状态原因</dt><dd>{reason}</dd></div>}
          </dl>
          {decryptFailed && <p className="muted break-text">凭据解密失败时，也可检查 <code>DY_VAULT_SECRET_KEY</code> 与 <code>/data/secret.key</code> 的配置。</p>}
          <ul className="row wrap account-cookie-keys" aria-label="推荐 Cookie 键状态">{recommended.map((key) => {
            const available = !incomplete.includes(key)
            return <li key={key} className={`row tone-${available ? 'ok' : 'warn'}`}>
              <i className="status-dot" aria-hidden="true" /><code>{key}</code><small>{available ? '已具备' : '缺失'}</small>
            </li>
          })}</ul>
          {account.sync_cursors.length > 0 && <ul className="stack tight" aria-label="同步游标">{account.sync_cursors.map((cursor) =>
            <li key={cursor.scope_key} className="cursor-row">
              <span className="break-text">{syncCursorLabel(cursor.scope_key)}</span>
              <small className="cursor-status">{cursor.backfill_completed ? '已完成' : '回填中'}</small>
              <small>增量 <Time value={cursor.last_incremental_at} mode="short" /> · 深扫 <Time value={cursor.last_deep_sync_at} mode="short" /></small>
              {cursor.backfill_cursor && <small className="break-text">游标 <code>{cursor.backfill_cursor}</code></small>}
            </li>)}</ul>}
        </div>
      </Disclosure>
      <AccountPolicyForm account={account} busy={disabled} />
    </div>
  </article>
}

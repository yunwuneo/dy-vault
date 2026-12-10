import { ChevronDown, Ellipsis, KeyRound, Pause, Play } from 'lucide-react'
import { useRef } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { AccountView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useCountdown } from '../../hooks/useCountdown'
import { accountLabel, withAccountParam } from '../../utils/accounts'
import { accountLabels, scopeLabels, statusTone } from '../../utils/labels'
import { AccountBadge } from '../AccountBadge'
import { useVault } from '../Layout/VaultProvider'
import { CopyValue, ErrorNotice, Pill, Time } from '../ui'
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
  const credentials = Boolean(account.credentials_updated_at)
  const missing = new Set(meta.missing_recommended_keys.map((key) => key.toLowerCase()))
  const present = new Set(meta.present_keys.map((key) => key.toLowerCase()))
  const cooldown = useCountdown(Date.parse(account.cooldown_until ?? '') || 0)
  const disabled = action.pending || probePendingIds.has(account.id)
  const bodyId = `account-body-${account.id}`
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
        aria-label={`${expanded ? '收起' : '展开'} ${accountLabel(account)}`} onClick={toggle}>
        <ChevronDown size={16} className={expanded ? 'chevron-open' : ''} />
        <AccountBadge account={account} size="lg" label />
        <Pill tone={statusTone(status)} dot>{accountLabels[status]}</Pill>
      </button>
      <div className="row wrap">
        <button className="button small" type="button" onClick={importCookie} disabled={disabled}>
          <KeyRound size={14} />{credentials ? '更新 Cookie' : '导入 Cookie'}
        </button>
        <ProbeButton account={account} compact disabled={action.pending} />
        {status === 'active' && <button type="button" className="button small" onClick={() => changeState('pause')} disabled={disabled}><Pause size={14} />暂停</button>}
        {credentials && status !== 'active' && status !== 'unconfigured' && <button type="button" className="button small"
          onClick={() => changeState('resume')} disabled={disabled || cooldown > 0}><Play size={14} />验证并恢复</button>}
        <details ref={menu} className="popover" onKeyDown={(event) => {
          if (event.key !== 'Escape' || !event.currentTarget.open) return
          event.preventDefault()
          event.stopPropagation()
          closeMenu()
          event.currentTarget.querySelector('summary')?.focus()
        }}>
          <summary className="button small icon-button" aria-label="更多账号操作" title="更多账号操作"><Ellipsis size={17} /></summary>
          <div className="popover-panel">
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
        <div><dt>sec_uid</dt><dd><CopyValue value={account.sec_uid} label="复制 sec_uid" /></dd></div>
        <div><dt>凭据指纹</dt><dd><code>{meta.fingerprint_sha256_8 ?? '—'}</code>
          {meta.cookie_count !== null && <small className="muted"> · {meta.cookie_count} 项</small>}</dd></div>
        <div><dt>最近探测</dt><dd><Time value={account.last_health_check_at} fallback="尚未探测" /></dd></div>
      </dl>
      {cooldown > 0 && <p className="notice tone-warn">请求冷却至 <Time value={account.cooldown_until} />。</p>}
      {reason && <p className={`notice tone-${statusTone(status)} break-text`}>{reason}
        {/invalidtag|decrypt/i.test(reason) && '。请重新导入 Cookie，或检查 DY_VAULT_SECRET_KEY 与 /data/secret.key 的配置。'}</p>}
      <div className="stack tight">
        <h3>推荐 Cookie 键完整度</h3>
        <div className="row wrap">{recommended.map((key) => {
          const available = present.has(key.toLowerCase()) && !missing.has(key.toLowerCase())
          return <Pill key={key} tone={available ? 'ok' : 'warn'} dot><code>{key}</code>{!available && '缺失'}</Pill>
        })}</div>
        {account.credentials_updated_at && <small className="muted">最近导入 <Time value={account.credentials_updated_at} /></small>}
      </div>
      {account.sync_cursors.length > 0 && <details className="inline-details"><summary>各维度回填与对账游标</summary>
        <ul className="stack tight">{account.sync_cursors.map((cursor) => <li key={cursor.scope_key} className="cursor-row">
          <span className="break-text">{scopeLabels[cursor.scope_key as keyof typeof scopeLabels] ?? cursor.scope_key}</span>
          <Pill tone={cursor.backfill_completed ? 'ok' : 'neutral'}>{cursor.backfill_completed ? '已完成' : '回填中'}</Pill>
          <small>增量 <Time value={cursor.last_incremental_at} mode="short" /> · 深扫 <Time value={cursor.last_deep_sync_at} mode="short" /></small>
        </li>)}</ul>
      </details>}
      <AccountPolicyForm account={account} busy={disabled} />
    </div>
  </article>
}

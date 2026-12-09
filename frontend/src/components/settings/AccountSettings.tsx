import { KeyRound, Pause, Play, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { api } from '../../api/client'
import type { AccountView } from '../../api/types'
import { useCountdown } from '../../hooks/useCountdown'
import { useAction } from '../../hooks/useAction'
import { accountLabels, statusTone } from '../../utils/labels'
import { useVault } from '../Layout/VaultProvider'
import { CopyValue, ErrorNotice, Pill, Time } from '../ui'
import { ProbeButton } from './ProbeButton'

const recommended = ['sessionid', 'sessionid_ss', 'ttwid', 'uifid', 'msToken']

export function AccountSettings({ account, openImport }: { account: AccountView; openImport: () => void }) {
  const { updateAccount, notify, probePending } = useVault()
  const action = useAction()
  const [secUid, setSecUid] = useState<string>()
  const currentSecUid = account.sec_uid ?? ''
  const manualSecUid = secUid ?? currentSecUid
  const { credentials_meta: meta, auth_status: status, auth_status_reason: reason } = account
  const credentials = Boolean(account.credentials_updated_at)
  const missing = new Set(meta.missing_recommended_keys.map((key) => key.toLowerCase()))
  const present = new Set(meta.present_keys.map((key) => key.toLowerCase()))
  const showCooldown = useCountdown(Date.parse(account.cooldown_until ?? '') || 0) > 0
  function changeState(command: 'pause' | 'resume') {
    void action.run(async () => {
      const result = await api.accountAction(account.id, command)
      updateAccount(result)
      if (command === 'pause') notify('同步已手动暂停')
      else notify(`恢复结果 · ${accountLabels[result.auth_status]}`, result.auth_status === 'active' ? 'ok' : 'warn')
    })
  }

  return <section className="panel stack" id="account" aria-labelledby="account-title">
    <div className="panel-heading"><h2 id="account-title">账号与凭据</h2><Pill tone={statusTone(status)} dot>{accountLabels[status]}</Pill></div>
    <div className="row wrap"><strong className="break-text">{account.label}</strong><Pill><code>{account.adapter_name}</code></Pill></div>
    <dl className="facts account-facts">
      <div><dt>抖音昵称</dt><dd>{account.nickname || '—'}</dd></div>
      <div><dt>sec_uid</dt><dd><CopyValue value={account.sec_uid} label="复制 sec_uid" /></dd></div>
      <div><dt>凭据指纹</dt><dd>
        <code>{meta.fingerprint_sha256_8 ?? '—'}</code>{meta.cookie_count !== null && <small className="muted"> · {meta.cookie_count} 项</small>}
      </dd></div>
      <div><dt>最近探测</dt><dd><Time value={account.last_health_check_at} fallback="尚未探测" /></dd></div>
    </dl>
    {showCooldown && <p className="notice tone-warn">当前处于限流退避期，预计恢复时间 <Time value={account.cooldown_until} />。</p>}
    {reason && <div className={`notice tone-${statusTone(status)} break-text`}><span>{reason}
      {/invalidtag|decrypt/i.test(reason) && '。请重新导入 Cookie，或检查 DY_VAULT_SECRET_KEY 与 /data/secret.key 的配置。'}</span></div>}
    <div className="stack tight">
      <h3>推荐 Cookie 键完整度</h3>
      <div className="row wrap" aria-label="推荐 Cookie 键">
        {recommended.map((key) => {
          const available = present.has(key.toLowerCase()) && !missing.has(key.toLowerCase())
          return <Pill key={key} tone={available ? 'ok' : 'warn'} dot><code>{key}</code>{!available && '缺失'}</Pill>
        })}
      </div>
      {recommended.some((key) => !present.has(key.toLowerCase()) || missing.has(key.toLowerCase())) &&
        <small className="muted">缺失推荐字段可能影响登录态探测或私密收藏读取。</small>}
      {account.credentials_updated_at && <small className="muted">最近导入 <Time value={account.credentials_updated_at} /></small>}
    </div>
    <div className="row wrap">
      <button className={`button ${status === 'active' || status === 'paused_manual' ? '' : 'primary'}`} type="button"
        onClick={openImport} disabled={action.pending || probePending}><KeyRound size={16} />{credentials ? '更新 Cookie' : '导入 Cookie'}</button>
      <ProbeButton disabled={action.pending} />
      {status === 'active' && <button className="button" onClick={() => changeState('pause')} disabled={action.pending || probePending}
        title="暂停自动同步，保留当前同步策略"><Pause size={16} />暂停同步</button>}
      {credentials && status !== 'active' && status !== 'unconfigured' && <button className="button" onClick={() => changeState('resume')}
        disabled={action.pending || probePending || Boolean(showCooldown)} title="验证登录态后恢复自动同步"><Play size={16} />验证并恢复</button>}
    </div>
    <ErrorNotice error={action.error} />
    <details className="inline-details">
      <summary>高级选项 · 手工兜底 sec_uid</summary>
      <form className="stack tight" onSubmit={(event) => {
        event.preventDefault()
        void action.run(async () => {
          const result = await api.patchAccount(account.id, { sec_uid: manualSecUid.trim() || null })
          updateAccount(result)
          setSecUid(undefined)
          notify('sec_uid 已保存')
        })
      }}>
        <div className="row wrap"><input className="mono grow" aria-label="手工兜底 sec_uid" value={manualSecUid} maxLength={2048}
          readOnly={action.pending} onChange={(event) => setSecUid(event.target.value)} />
          <button className="button" type="submit" disabled={action.pending || probePending || manualSecUid.trim() === currentSecUid}>保存 sec_uid</button></div>
        <small className="muted">读取点赞列表需要 sec_uid。登录态探测通常会自动获取该字段。</small>
      </form>
    </details>
  </section>
}

export function AccountSetup({ start, pending, error }: { start: () => void; pending: boolean; error: unknown }) {
  return <section className="panel stack" id="account" aria-labelledby="account-title">
    <div className="panel-heading"><h2 id="account-title">账号与凭据</h2><Pill dot>待配置</Pill></div>
    <p className="muted">创建默认账号后，可导入抖音 Cookie 来同步你的点赞与收藏。</p>
    <ErrorNotice error={error} />
    <button className="button primary fit" type="button" disabled={pending} onClick={start}>
      <ShieldCheck size={16} />{pending ? '正在创建默认账号…' : '创建默认账号并导入 Cookie'}
    </button>
  </section>
}

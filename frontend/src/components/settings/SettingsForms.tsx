import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { AccountView, RuntimeSettings, SyncScope } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { accountSettingsLink } from '../../utils/accounts'
import { accountLabels, scopeLabels } from '../../utils/labels'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, ErrorNotice, Pill } from '../ui'

type SyncDraft = { secUid?: string; label?: string; enabled?: boolean; scopes?: SyncScope[]; poll?: string; deep?: string }
const scopeOptions = ['like', 'bookmark', 'collections'] as const

export function AccountPolicyForm({ account, busy }: { account: AccountView; busy: boolean }) {
  const [draft, setDraft] = useState<SyncDraft>({})
  const { updateAccount, notify } = useVault()
  const action = useAction()
  const enabled = draft.enabled ?? account.sync_enabled
  const scopes = draft.scopes ?? account.sync_scopes
  const label = draft.label ?? account.label
  const poll = draft.poll ?? String(account.poll_interval_minutes)
  const deep = draft.deep ?? String(account.deep_sync_interval_days)
  const secUid = draft.secUid ?? account.sec_uid ?? ''
  const changed = secUid.trim() !== (account.sec_uid ?? '') || label.trim() !== account.label || enabled !== account.sync_enabled || Number(poll) !== account.poll_interval_minutes
    || Number(deep) !== account.deep_sync_interval_days || scopes.length !== account.sync_scopes.length
    || scopes.some((scope) => !account.sync_scopes.includes(scope))

  const conflict = action.error instanceof ApiError && action.error.code === 'CONFLICT_ACCOUNT_DUPLICATE' ? action.error.details : null
  const duplicate = conflict && typeof conflict === 'object' && !Array.isArray(conflict) ? conflict : null
  const duplicateId = typeof duplicate?.existing_account_id === 'number' ? duplicate.existing_account_id : undefined

  return <form className="account-policy stack" aria-label="定时同步策略" onSubmit={(event) => {
    event.preventDefault()
    if (!changed || !label.trim()) return
    void action.run(async () => {
      const result = await api.patchAccount(account.id, {
        ...(secUid.trim() !== (account.sec_uid ?? '') && { sec_uid: secUid.trim() || null }),
        ...(label.trim() !== account.label && { label: label.trim() }),
        ...(enabled !== account.sync_enabled && { sync_enabled: enabled }),
        ...(draft.scopes !== undefined && { sync_scopes: scopes }),
        ...(Number(poll) !== account.poll_interval_minutes && { poll_interval_minutes: Number(poll) }),
        ...(Number(deep) !== account.deep_sync_interval_days && { deep_sync_interval_days: Number(deep) }),
      })
      updateAccount(result)
      setDraft({})
      notify('同步策略已保存')
    })
  }}>
    <div className="row wrap"><h3>定时同步策略</h3>{changed && <Pill tone="warn">未保存</Pill>}</div>
    <fieldset className="stack" disabled={action.pending || busy}>
      <label className="field">账号展示名<input value={label} required maxLength={128} onChange={(event) => setDraft({ ...draft, label: event.target.value })} /></label>
      <details className="inline-details"><summary>高级选项 · 手工兜底 sec_uid</summary>
        <label className="field">sec_uid<input className="mono" maxLength={2048} value={secUid}
          onChange={(event) => setDraft({ ...draft, secUid: event.target.value })} />
          <small className="muted">读取点赞列表需要 sec_uid。登录态探测通常会自动获取该字段。</small>
        </label>
      </details>
      <label className="checkbox"><input type="checkbox" checked={enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />启用定时同步</label>
      {account.auth_status !== 'active' && <p className="muted">账号当前为「{accountLabels[account.auth_status]}」。恢复正常后，定时同步按此设置执行。</p>}
      <fieldset className="stack tight"><legend>同步维度</legend>
        <div className="row wrap">{scopeOptions.map((scope) => <label className="checkbox" key={scope}>
          <input type="checkbox" checked={scopes.includes(scope)} onChange={(event) => setDraft({
            ...draft, scopes: event.target.checked ? [...scopes, scope] : scopes.filter((value) => value !== scope),
          })} />{scopeLabels[scope]}</label>)}</div>
      </fieldset>
      {scopes.length === 0 && <p className="notice tone-warn" role="alert">至少启用一个维度，定时同步才会抓取新作品。</p>}
      <div className="field-grid">
        <label className="field">增量轮询周期（分钟）<input type="number" min={15} max={43200} step={1} required value={poll}
          onChange={(event) => setDraft({ ...draft, poll: event.target.value })} /><small className="muted">低风控推荐值 120 分钟</small></label>
        <label className="field">深度对账周期（天）<input type="number" min={1} max={365} step={1} required value={deep}
          onChange={(event) => setDraft({ ...draft, deep: event.target.value })} /><small className="muted">低风控推荐值 7 天</small></label>
      </div>
      {Number(poll) >= 15 && Number(poll) < 30 && <p className="notice tone-warn">频繁请求可能增加触发验证的概率，建议间隔至少 60 分钟。</p>}
    </fieldset>
    <ErrorNotice error={action.error}>{duplicateId !== undefined && <Link className="button small" to={accountSettingsLink(duplicateId)}>
      {duplicate?.archived === true ? '查看已有的归档账号' : '查看已有账号'}
    </Link>}</ErrorNotice>
    <div className="actions"><button className="button" disabled={!changed || action.pending} type="button"
      onClick={() => { setDraft({}); action.setError(undefined) }}>还原更改</button>
      <button className="button primary" disabled={!changed || !label.trim() || busy || action.pending} type="submit">保存同步策略</button></div>
  </form>
}

type NumericKey = Exclude<keyof RuntimeSettings, 'download_author_avatar' | 'download_video_audio_track' | 'download_auto_retry_enabled'>
type Field = { key: NumericKey; label: string; unit?: string; min: number; max?: number; recommended: number; decimal?: boolean }
const maxMb = 2 ** 31 - 1
const groups: { title: string; fields: Field[] }[] = [
  { title: '采集节拍与分页预算', fields: [
    { key: 'request_delay_min_sec', label: '最小请求延迟', unit: '秒', min: 1, max: 300, recommended: 2.5, decimal: true },
    { key: 'request_delay_max_sec', label: '最大请求延迟', unit: '秒', min: 1, max: 300, recommended: 5.5, decimal: true },
    { key: 'jitter_minutes', label: '定时巡检抖动', unit: '分钟', min: 0, max: 1440, recommended: 15 },
    { key: 'incremental_stop_threshold', label: '增量早停阈值', unit: '条', min: 1, recommended: 20 },
    { key: 'backfill_max_pages_per_run', label: '单轮增量回填预算', unit: '页', min: 1, max: 500, recommended: 30 },
    { key: 'deep_max_pages_safety_limit', label: '深扫安全页数上限', unit: '页', min: 1, max: 2000, recommended: 2000 },
  ] },
  { title: '多账号同步与全局限速', fields: [
    { key: 'max_concurrent_sync_accounts', label: '最大并行同步账号数', min: 1, max: 4, recommended: 1 },
    { key: 'account_sync_stagger_sec', label: '账号启动错峰', unit: '秒', min: 0, max: 3600, recommended: 30 },
    { key: 'global_request_delay_min_sec', label: '全局最小请求延迟', unit: '秒', min: 0, max: 300, recommended: 2, decimal: true },
    { key: 'global_request_delay_max_sec', label: '全局最大请求延迟', unit: '秒', min: 0, max: 300, recommended: 4, decimal: true },
  ] },
  { title: '下载并发与磁盘保护', fields: [
    { key: 'download_concurrency', label: '最大下载并发', min: 1, max: 4, recommended: 2 },
    { key: 'max_video_size_mb', label: '单视频体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 2048 },
    { key: 'max_other_asset_size_mb', label: '其他单资产体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 100 },
    { key: 'min_free_disk_mb', label: '最低预留磁盘空间', unit: 'MB', min: 64, max: maxMb, recommended: 1024 },
  ] },
]
const retryFields: Field[] = [
  { key: 'download_max_attempts', label: '最大尝试次数', min: 1, max: 10, recommended: 3 },
  { key: 'download_retry_base_delay_sec', label: '初始退避', unit: '秒', min: 10, max: 86400, recommended: 60 },
  { key: 'download_retry_max_delay_sec', label: '最大退避', unit: '秒', min: 10, max: 604800, recommended: 3600 },
]
const fields = [...groups, { fields: retryFields }].flatMap((group) => group.fields)
const switches = [
  { key: 'download_author_avatar', title: '保存作者头像快照', recommended: true },
  { key: 'download_video_audio_track', title: '为视频额外保存独立音轨', recommended: false },
] as const
type SettingsDraft = Partial<Record<NumericKey, string> & Pick<RuntimeSettings, typeof switches[number]['key'] | 'download_auto_retry_enabled'>>

export function DownloadSettings({ settings }: { settings: RuntimeSettings }) {
  const { settings: resource, stats, notify } = useVault()
  const [draft, setDraft] = useState<SettingsDraft>({})
  const action = useAction()
  const numericValue = (key: NumericKey) => draft[key] ?? String(settings[key])
  const patch: Partial<RuntimeSettings> = {}
  for (const { key } of fields) {
    if (draft[key] !== undefined && Number(draft[key]) !== settings[key]) patch[key] = Number(draft[key])
  }
  for (const { key } of switches) {
    if (draft[key] !== undefined && draft[key] !== settings[key]) patch[key] = draft[key]
  }
  const autoRetry = draft.download_auto_retry_enabled ?? settings.download_auto_retry_enabled
  if (autoRetry !== settings.download_auto_retry_enabled) patch.download_auto_retry_enabled = autoRetry
  const dirty = Object.keys(patch).length > 0 || fields.some(({ key }) => draft[key] === '')
  const ordered = Number(numericValue('request_delay_max_sec')) >= Number(numericValue('request_delay_min_sec'))
  const globalOrdered = Number(numericValue('global_request_delay_max_sec')) >= Number(numericValue('global_request_delay_min_sec'))
  const retryOrdered = Number(numericValue('download_retry_max_delay_sec')) >= Number(numericValue('download_retry_base_delay_sec'))
  function validNumber({ key, decimal, min, max }: Field) {
    const input = numericValue(key)
    const value = Number(input)
    return Boolean(input) && (decimal ? Number.isFinite(value) : Number.isSafeInteger(value)) && value >= min && (max === undefined || value <= max)
  }
  const retryValid = retryOrdered && retryFields.every(validNumber)
  const valid = ordered && globalOrdered && retryValid && groups.every((group) => group.fields.every(validNumber))
  function recommend() {
    const values: SettingsDraft = {}
    for (const { key, recommended } of fields) values[key] = String(recommended)
    for (const { key, recommended } of switches) values[key] = recommended
    values.download_auto_retry_enabled = true
    setDraft(values)
  }
  const retries = retryValid ? Number(numericValue('download_max_attempts')) - 1 : 0
  const example = Array.from({ length: retries }, (_, index) =>
    Math.min(Number(numericValue('download_retry_max_delay_sec')), Number(numericValue('download_retry_base_delay_sec')) * 2 ** index)
  ).map((seconds) => seconds % 60 === 0 ? `${seconds / 60} 分钟` : `${seconds} 秒`).join(' → ')
  function numberField({ key, label, unit, min, max, decimal, recommended }: Field) {
    return <label className="field" key={key}>{label}{unit && `（${unit}）`}
      <input type="number" required value={numericValue(key)} min={min} max={max} step={decimal ? 'any' : 1}
        onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
      <small className="muted">低风控推荐值 {recommended}{unit && ` ${unit}`}</small>
    </label>
  }
  return <form className="panel stack" id="download-settings" aria-labelledby="download-settings-title" onSubmit={(event) => {
    event.preventDefault()
    if (!valid || !dirty) return
    void action.run(async () => {
      const updated = await api.patchSettings(patch)
      resource.mutate(() => updated)
      invalidate('settings', 'stats')
      setDraft({})
      notify('全局设置已保存')
    })
  }}>
    <h2 id="download-settings-title">同步与下载</h2>
    {groups.map((group) => <fieldset className="stack settings-group" key={group.title} disabled={action.pending}>
      <legend>{group.title}</legend>
      <div className="field-grid">
        {group.fields.map((field) => {
          const { key, label, recommended } = field
          return key === 'download_concurrency' || key === 'max_concurrent_sync_accounts'
          ? <div className="field" key={key}><span>{label}</span>
            <div className="segmented options fit" role="group" aria-label={label}>
              {[1, 2, 3, 4].map((count) => <button key={count} type="button" aria-pressed={numericValue(key) === String(count)}
                className={numericValue(key) === String(count) ? 'selected' : ''}
                onClick={() => setDraft({ ...draft, [key]: String(count) })}>{count}{count === recommended && '（推荐）'}</button>)}</div>
          </div> : numberField(field)
        })}
      </div>
      {group === groups[0] && !ordered && <p className="notice tone-warn" role="alert">最大请求延迟必须大于或等于最小请求延迟。</p>}
      {group === groups[1] && Number(numericValue('max_concurrent_sync_accounts')) >= 2 &&
        <p className="notice tone-warn">并行同步会增加请求密度，建议保留账号错峰和全局延迟。</p>}
      {group === groups[1] && !globalOrdered && <p className="notice tone-warn" role="alert">全局最大请求延迟必须大于或等于最小值。</p>}
      {group === groups[2] && stats.data && <p className="muted">可用空间 · /library <Bytes value={stats.data.library_free_bytes} /> · /data <Bytes value={stats.data.data_free_bytes} /></p>}
    </fieldset>)}
    <fieldset className="stack settings-group" disabled={action.pending}><legend>下载自动退避重试</legend>
      <label className="row"><input className="switch" type="checkbox" role="switch" checked={autoRetry}
        onChange={(event) => setDraft({ ...draft, download_auto_retry_enabled: event.target.checked })} />启用自动重试</label>
      <div className="field-grid">{retryFields.map(numberField)}</div>
      {!retryOrdered && <p className="notice tone-warn" role="alert">最大退避必须大于或等于初始退避。</p>}
      {retryOrdered && !retryValid && <p className="notice tone-warn" role="alert">请填写有效的尝试次数与退避间隔。</p>}
      {autoRetry ? retryValid && <small className="muted">{retries > 0 ? `退避示例 · ${example}（实际时间含抖动）`
        : '仅尝试一次，无自动重试。'}</small> : <small className="muted">自动重试已关闭。</small>}
    </fieldset>
    <fieldset className="stack tight settings-group" disabled={action.pending}><legend>附加归档资产</legend>
      {switches.map(({ key, title }) => <label className="checkbox" key={key}>
        <input type="checkbox" checked={draft[key] ?? settings[key]} onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })} />{title}</label>)}
      <small className="muted">图文与实况的背景音乐始终随作品归档。</small>
    </fieldset>
    <ErrorNotice error={action.error} />
    <div className="spread wrap"><button className="button" type="button" onClick={recommend} disabled={action.pending}>填入低风控推荐值</button>
      <div className="actions"><button className="button" type="button" disabled={!dirty || action.pending}
        onClick={() => { setDraft({}); action.setError(undefined) }}>还原更改</button>
        <button className="button primary" type="submit" disabled={!dirty || !valid || action.pending}>保存全局设置</button></div>
    </div>
  </form>
}

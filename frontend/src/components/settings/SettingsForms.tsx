import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { AccountView, QuietHoursWindow, RuntimeSettings, SyncScope } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { accountSettingsLink } from '../../utils/accounts'
import { accountLabels, scopeLabels } from '../../utils/labels'
import { validateQuietHours } from '../../utils/quietHours'
import { Disclosure } from '../Disclosure'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, ErrorNotice } from '../ui'
import { QuietHoursEditor } from './QuietHoursEditor'

type SyncDraft = { secUid?: string; label?: string; enabled?: boolean; scopes?: SyncScope[]; poll?: string; deep?: string; quietEnabled?: boolean; quietHours?: QuietHoursWindow[]; quietTzOffset?: number }
const scopeOptions = ['like', 'bookmark', 'collections', 'creators'] as const
const recommendedPoll = 120
const recommendedDeep = 7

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
  const quietEnabled = draft.quietEnabled ?? account.quiet_hours_enabled
  const quietHours = draft.quietHours ?? account.quiet_hours
  const quietTzOffset = draft.quietTzOffset ?? account.quiet_hours_tz_offset_minutes
  const quietHoursChanged = JSON.stringify(quietHours) !== JSON.stringify(account.quiet_hours)
  const quietTzChanged = quietHours.length > 0 && quietTzOffset !== account.quiet_hours_tz_offset_minutes
  const quietValidation = validateQuietHours(quietEnabled, quietHours)
  const changed = secUid.trim() !== (account.sec_uid ?? '') || label.trim() !== account.label || enabled !== account.sync_enabled || Number(poll) !== account.poll_interval_minutes
    || Number(deep) !== account.deep_sync_interval_days || scopes.length !== account.sync_scopes.length
    || scopes.some((scope) => !account.sync_scopes.includes(scope)) || quietEnabled !== account.quiet_hours_enabled || quietHoursChanged || quietTzChanged

  const conflict = action.error instanceof ApiError && action.error.code === 'CONFLICT_ACCOUNT_DUPLICATE' ? action.error.details : null
  const duplicate = conflict && typeof conflict === 'object' && !Array.isArray(conflict) ? conflict : null
  const duplicateId = typeof duplicate?.existing_account_id === 'number' ? duplicate.existing_account_id : undefined

  return <form className="account-policy stack" aria-label="定时同步策略" onSubmit={(event) => {
    event.preventDefault()
    if (!changed || !label.trim() || quietValidation.hasBlockingError || busy || action.pending) return
    void action.run(async () => {
      const result = await api.patchAccount(account.id, {
        ...(secUid.trim() !== (account.sec_uid ?? '') && { sec_uid: secUid.trim() || null }),
        ...(label.trim() !== account.label && { label: label.trim() }),
        ...(enabled !== account.sync_enabled && { sync_enabled: enabled }),
        ...(draft.scopes !== undefined && { sync_scopes: scopes }),
        ...(Number(poll) !== account.poll_interval_minutes && { poll_interval_minutes: Number(poll) }),
        ...(Number(deep) !== account.deep_sync_interval_days && { deep_sync_interval_days: Number(deep) }),
        ...(quietEnabled !== account.quiet_hours_enabled && { quiet_hours_enabled: quietEnabled }),
        ...(quietHoursChanged && { quiet_hours: quietHours }),
        ...(quietTzChanged && { quiet_hours_tz_offset_minutes: quietTzOffset }),
      })
      updateAccount(result)
      setDraft({})
      notify('同步策略已保存')
    })
  }}>
    <div className="panel-heading">
      <div className="row wrap"><h3>定时同步策略</h3>{changed && <small className="text-warn">未保存</small>}</div>
      <button type="button" className="button small flat" disabled={action.pending || busy}
        title="仅恢复轮询与深扫周期的推荐值，不修改同步维度与休眠时段"
        onClick={() => setDraft({ ...draft, poll: String(recommendedPoll), deep: String(recommendedDeep) })}>恢复推荐值</button>
    </div>
    <fieldset className="stack" disabled={action.pending || busy}>
      <label className="field">账号展示名<input value={label} required maxLength={128} onChange={(event) => setDraft({ ...draft, label: event.target.value })} /></label>
      <Disclosure variant="ghost" title="手动指定 sec_uid">
        <label className="field">sec_uid<input className="mono" maxLength={2048} value={secUid}
          onChange={(event) => setDraft({ ...draft, secUid: event.target.value })} />
          <small className="muted">读取点赞列表需要 sec_uid。登录态探测通常会自动获取该字段。</small>
        </label>
      </Disclosure>
      <label className="row fit"><input className="switch" type="checkbox" role="switch" checked={enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />启用定时同步</label>
      {account.auth_status !== 'active' && <p className="muted">账号当前为「{accountLabels[account.auth_status]}」。恢复正常后，定时同步按此设置执行。</p>}
      <fieldset className="stack tight"><legend>同步维度</legend>
        <div className="row wrap">{scopeOptions.map((scope) => <label className="checkbox" key={scope}>
          <input type="checkbox" checked={scopes.includes(scope)} onChange={(event) => setDraft({
            ...draft, scopes: event.target.checked ? [...scopes, scope] : scopes.filter((value) => value !== scope),
          })} />{scope === 'creators' ? '博主作品' : scopeLabels[scope]}</label>)}</div>
        <small className="muted">博主作品会同步已启用同步的在线博主。首次同步会回填历史作品。
          {account.creators_count === 0 && <> <Link to={`/creators?account_id=${account.id}&add=following`}>添加博主</Link></>}
        </small>
      </fieldset>
      {scopes.length === 0 && <p className="notice tone-warn" role="alert">至少启用一个维度，定时同步才会抓取新作品。</p>}
      <div className="field-grid">
        <label className="field">增量轮询周期（分钟）<input type="number" min={15} max={43200} step={1} required value={poll}
          placeholder={String(recommendedPoll)} title={`推荐值 ${recommendedPoll} 分钟`}
          onChange={(event) => setDraft({ ...draft, poll: event.target.value })} /></label>
        <label className="field">深度对账周期（天）<input type="number" min={1} max={365} step={1} required value={deep}
          placeholder={String(recommendedDeep)} title={`推荐值 ${recommendedDeep} 天`}
          onChange={(event) => setDraft({ ...draft, deep: event.target.value })} /></label>
      </div>
      {Number(poll) >= 15 && Number(poll) < 30 && <p className="notice tone-warn">频繁请求可能增加触发验证的概率，建议间隔至少 60 分钟。</p>}
      <QuietHoursEditor enabled={quietEnabled} windows={quietHours} tzOffsetMinutes={quietTzOffset} syncEnabled={enabled}
        disabled={action.pending || busy} onChange={(next) => setDraft({ ...draft, quietEnabled: next.enabled, quietHours: next.windows, quietTzOffset: next.tzOffsetMinutes })} />
    </fieldset>
    <ErrorNotice error={action.error}>{duplicateId !== undefined && <Link className="button small" to={accountSettingsLink(duplicateId)}>
      {duplicate?.archived === true ? '查看已有的归档账号' : '查看已有账号'}
    </Link>}</ErrorNotice>
    <div className="actions"><button className="button" disabled={!changed || action.pending} type="button"
      onClick={() => { setDraft({}); action.setError(undefined) }}>还原更改</button>
      <button className="button primary" disabled={!changed || !label.trim() || quietValidation.hasBlockingError || busy || action.pending} type="submit">保存同步策略</button></div>
  </form>
}

type NumericKey = Exclude<
  keyof RuntimeSettings,
  | 'download_author_avatar'
  | 'download_video_audio_track'
  | 'download_auto_retry_enabled'
  | 'interaction_upstream_sync_enabled'
>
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
  { title: '其他资产', fields: [
    { key: 'max_other_asset_size_mb', label: '其他单资产体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 100 },
  ] },
]
const commonFields: Field[] = [
  { key: 'download_concurrency', label: '最大下载并发', min: 1, max: 4, recommended: 2 },
  { key: 'max_video_size_mb', label: '单视频体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 2048 },
  { key: 'min_free_disk_mb', label: '最低预留磁盘空间', unit: 'MB', min: 64, max: maxMb, recommended: 1024 },
]
const retryFields: Field[] = [
  { key: 'download_max_attempts', label: '最大尝试次数', min: 1, max: 10, recommended: 3 },
  { key: 'download_retry_base_delay_sec', label: '初始退避', unit: '秒', min: 10, max: 86400, recommended: 60 },
  { key: 'download_retry_max_delay_sec', label: '最大退避', unit: '秒', min: 10, max: 604800, recommended: 3600 },
]
const advancedFields = [...groups.flatMap((group) => group.fields), ...retryFields]
const fields = [...commonFields, ...advancedFields]
const switches = [
  { key: 'download_auto_retry_enabled', title: '下载失败自动重试', recommended: true },
  { key: 'download_author_avatar', title: '保存作者头像快照', recommended: true },
  { key: 'download_video_audio_track', title: '额外保存独立音轨', recommended: false },
  { key: 'interaction_upstream_sync_enabled', title: '将点赞/收藏同步到抖音', recommended: false },
] as const
type SettingsDraft = Partial<Record<NumericKey, string> & Pick<RuntimeSettings, typeof switches[number]['key']>>

export function DownloadSettings({ settings }: { settings: RuntimeSettings }) {
  const { settings: resource, stats, storage, notify } = useVault()
  const [draft, setDraft] = useState<SettingsDraft>({})
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const fieldId = useId()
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
  const upstreamInteractionSync = draft.interaction_upstream_sync_enabled ?? settings.interaction_upstream_sync_enabled
  const dirty = Object.keys(patch).length > 0 || fields.some(({ key }) => draft[key] === '')
  const advancedDirtyCount = advancedFields.filter(({ key }) => key in patch || draft[key] === '').length
  const ordered = Number(numericValue('request_delay_max_sec')) >= Number(numericValue('request_delay_min_sec'))
  const globalOrdered = Number(numericValue('global_request_delay_max_sec')) >= Number(numericValue('global_request_delay_min_sec'))
  const retryOrdered = Number(numericValue('download_retry_max_delay_sec')) >= Number(numericValue('download_retry_base_delay_sec'))
  function validNumber({ key, decimal, min, max }: Field) {
    const input = numericValue(key)
    const value = Number(input)
    return Boolean(input) && (decimal ? Number.isFinite(value) : Number.isSafeInteger(value)) && value >= min && (max === undefined || value <= max)
  }
  const retryValid = retryOrdered && retryFields.every(validNumber)
  const advancedValid = ordered && globalOrdered && retryValid && groups.every(({ fields }) => fields.every(validNumber))
  const valid = advancedValid && commonFields.every(validNumber)
  if (!advancedValid && !advancedOpen) setAdvancedOpen(true)
  const advancedMeta = !advancedValid ? ' · 存在无效项' : advancedDirtyCount > 0 ? ` · 已改 ${advancedDirtyCount} 项` : ''
  function recommend() {
    const values: SettingsDraft = {}
    for (const { key, recommended } of fields) values[key] = String(recommended)
    for (const { key, recommended } of switches) values[key] = recommended
    setDraft(values)
  }
  const retries = retryValid ? Number(numericValue('download_max_attempts')) - 1 : 0
  const example = Array.from({ length: retries }, (_, index) =>
    Math.min(Number(numericValue('download_retry_max_delay_sec')), Number(numericValue('download_retry_base_delay_sec')) * 2 ** index)
  ).map((seconds) => seconds % 60 === 0 ? `${seconds / 60} 分钟` : `${seconds} 秒`).join(' → ')
  function numberField(field: Field, hint?: ReactNode) {
    const { key, label, unit, min, max, decimal, recommended } = field
    const invalid = !validNumber(field)
    const errorId = `${fieldId}-${key}-error`
    return <label className="field" key={key}>
      <span className="row wrap">{label}{unit && `（${unit}）`}{hint}</span>
      <input type="number" required value={numericValue(key)} min={min} max={max} step={decimal ? 'any' : 1}
        placeholder={String(recommended)} title={`推荐值 ${recommended}${unit ? ` ${unit}` : ''}`}
        aria-invalid={invalid || undefined} aria-describedby={invalid ? errorId : undefined}
        onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
      {invalid && <small id={errorId} className="text-warn">请输入{max === undefined ? `至少为 ${min} 的` : `${min} 至 ${max} 之间的`}{decimal ? '数值' : '整数'}。</small>}
    </label>
  }
  function renderNumberField(field: Field) {
    const { key, label, recommended } = field
    if (key === 'download_concurrency' || key === 'max_concurrent_sync_accounts') {
      return <div className="field" key={key}><span>{label}</span>
        <div className="segmented options fit" role="group" aria-label={label}>
          {[1, 2, 3, 4].map((count) => <button key={count} type="button" aria-pressed={numericValue(key) === String(count)}
            title={count === recommended ? `推荐值 ${recommended}` : undefined}
            className={numericValue(key) === String(count) ? 'selected' : ''}
            onClick={() => setDraft({ ...draft, [key]: String(count) })}>{count}</button>)}
        </div>
      </div>
    }
    if (key !== 'min_free_disk_mb') return numberField(field)
    const archive = storage.data
    const freeSpace = (archive || stats.data) && <small className="subtle settings-free-space">
      可用 <abbr title={archive?.configured_path}>媒体库</abbr> <Bytes value={archive ? archive.library_disk.free_bytes : stats.data?.library_free_bytes} />
      {' · 数据卷 '}<Bytes value={archive?.data.free_bytes ?? stats.data?.data_free_bytes} />
    </small>
    return <div className="stack tight" key={key}>
      {numberField(field, freeSpace)}
      {archive && <Link className="text-button fit" to="#storage">管理存储位置</Link>}
    </div>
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
    <div className="panel-heading">
      <div className="row wrap"><h2 id="download-settings-title">同步与下载</h2>{dirty && <small className="text-warn">未保存</small>}</div>
      <button className="button small flat" type="button" onClick={recommend} disabled={action.pending}>恢复推荐值</button>
    </div>
    <fieldset className="stack settings-common" disabled={action.pending}>
      <legend>常用设置</legend>
      <div className="field-grid">{commonFields.map(renderNumberField)}</div>
      <div className="row wrap settings-switches">{switches.map(({ key, title, recommended }) =>
        <label className="row" key={key} title={`推荐值 ${recommended ? '开启' : '关闭'}`}>
          <input className="switch" type="checkbox" role="switch" checked={draft[key] ?? settings[key]}
            onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })} />{title}
        </label>)}
      </div>
      <p className={upstreamInteractionSync ? 'notice tone-warn' : 'muted'}>
        {upstreamInteractionSync
          ? '已开启向抖音写回点赞/收藏：在 ReDou 内点赞或收藏仍存在的作品时会请求抖音写接口，大概率触发平台风控或验证导致失效，请谨慎开启。'
          : '「将点赞/收藏同步到抖音」默认关闭：在 ReDou 内操作仅本地保存，不影响正常同步时从抖音自动拉取账号已有的点赞与收藏状态。'}
      </p>
    </fieldset>
    <Disclosure variant="surface" title="高级采集与风控参数" meta={`${advancedFields.length} 项${advancedMeta}`}
      open={advancedOpen} onOpenChange={(open) => { if (open || advancedValid) setAdvancedOpen(open) }} lazy>
      <div className="stack">
        {groups.map((group) => <fieldset className="stack settings-group" key={group.title} disabled={action.pending}>
          <legend>{group.title}</legend>
          <div className="field-grid">{group.fields.map(renderNumberField)}</div>
          {group === groups[0] && !ordered && <p className="text-warn" role="alert">最大请求延迟必须大于或等于最小请求延迟。</p>}
          {group === groups[1] && !globalOrdered && <p className="text-warn" role="alert">全局最大请求延迟必须大于或等于最小值。</p>}
          {group === groups[1] && Number(numericValue('max_concurrent_sync_accounts')) >= 2 &&
            <p className="text-warn">并行同步会增加请求密度，建议保留账号错峰和全局延迟。</p>}
        </fieldset>)}
        <fieldset className="stack settings-group" disabled={action.pending}>
          <legend>下载退避</legend>
          <div className="field-grid">{retryFields.map((field) => numberField(field))}</div>
          {!retryOrdered && <p className="text-warn" role="alert">最大退避必须大于或等于初始退避。</p>}
          {autoRetry && retryValid && <small className="muted">{retries > 0 ? `退避示例 · ${example}（实际时间含抖动）`
            : '仅尝试一次，无自动重试。'}</small>}
        </fieldset>
      </div>
    </Disclosure>
    <ErrorNotice error={action.error} />
    <div className="actions"><button className="button" type="button" disabled={!dirty || action.pending}
      onClick={() => { setDraft({}); action.setError(undefined) }}>还原更改</button>
      <button className="button primary" type="submit" disabled={!dirty || !valid || action.pending}>保存全局设置</button>
    </div>
  </form>
}

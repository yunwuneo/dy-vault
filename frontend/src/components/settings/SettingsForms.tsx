import { useState } from 'react'
import { api } from '../../api/client'
import type { AccountView, RuntimeSettings, SyncScope } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { invalidate } from '../../stores/updates'
import { accountLabels, scopeLabels } from '../../utils/labels'
import { useVault } from '../Layout/VaultProvider'
import { Bytes, ErrorNotice } from '../ui'

type SyncDraft = { label?: string; enabled?: boolean; scopes?: SyncScope[]; poll?: string; deep?: string }
const scopeOptions = ['like', 'bookmark', 'collections'] as const

export function SyncSettings({ account }: { account: AccountView }) {
  const [draft, setDraft] = useState<SyncDraft>({})
  const { updateAccount, notify } = useVault()
  const action = useAction()
  const enabled = draft.enabled ?? account.sync_enabled
  const scopes = draft.scopes ?? account.sync_scopes
  const label = draft.label ?? account.label
  const poll = draft.poll ?? String(account.poll_interval_minutes)
  const deep = draft.deep ?? String(account.deep_sync_interval_days)
  const changed = label.trim() !== account.label || enabled !== account.sync_enabled || Number(poll) !== account.poll_interval_minutes
    || Number(deep) !== account.deep_sync_interval_days || scopes.length !== account.sync_scopes.length
    || scopes.some((scope) => !account.sync_scopes.includes(scope))

  return <form className="panel stack" id="sync" aria-labelledby="sync-settings-title" onSubmit={(event) => {
    event.preventDefault()
    if (!changed || !label.trim()) return
    void action.run(async () => {
      const result = await api.patchAccount(account.id, {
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
    <h2 id="sync-settings-title">定时同步策略</h2>
    <fieldset className="stack" disabled={action.pending}>
      <label className="field">账号展示名<input value={label} required maxLength={128} onChange={(event) => setDraft({ ...draft, label: event.target.value })} /></label>
      <label className="checkbox"><input type="checkbox" checked={enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />启用定时同步</label>
      {account.auth_status !== 'active' && <p className="muted">账号当前为「{accountLabels[account.auth_status]}」。恢复正常后，定时同步按此设置执行。</p>}
      <fieldset className="stack tight"><legend>同步维度</legend>
        <div className="row wrap">{scopeOptions.map((scope) => <label className="checkbox" key={scope}>
          <input type="checkbox" checked={scopes.includes(scope)} onChange={(event) => setDraft({
            ...draft, scopes: event.target.checked ? [...scopes, scope] : scopes.filter((value) => value !== scope),
          })} />{scopeLabels[scope]}</label>)}</div>
      </fieldset>
      {scopes.length === 0 && <p className="notice tone-warn">至少启用一个维度，定时同步才会抓取新作品。</p>}
      <div className="field-grid">
        <label className="field">增量轮询周期（分钟）<input type="number" min={15} max={43200} step={1} required value={poll}
          onChange={(event) => setDraft({ ...draft, poll: event.target.value })} /><small className="muted">低风控推荐值 120 分钟</small></label>
        <label className="field">深度对账周期（天）<input type="number" min={1} max={365} step={1} required value={deep}
          onChange={(event) => setDraft({ ...draft, deep: event.target.value })} /><small className="muted">低风控推荐值 7 天</small></label>
      </div>
      {Number(poll) >= 15 && Number(poll) < 30 && <p className="notice tone-warn">频繁请求可能增加触发验证的概率，建议间隔至少 60 分钟。</p>}
    </fieldset>
    <ErrorNotice error={action.error} />
    <div className="actions"><button className="button" disabled={!changed || action.pending} type="button"
      onClick={() => { setDraft({}); action.setError(undefined) }}>还原更改</button>
      <button className="button primary" disabled={!changed || !label.trim() || action.pending} type="submit">保存同步策略</button></div>
  </form>
}

type NumericKey = Exclude<keyof RuntimeSettings, 'download_author_avatar' | 'download_video_audio_track'>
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
  { title: '下载并发与磁盘保护', fields: [
    { key: 'download_concurrency', label: '最大下载并发', min: 1, max: 4, recommended: 2 },
    { key: 'max_video_size_mb', label: '单视频体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 2048 },
    { key: 'max_other_asset_size_mb', label: '其他单资产体积上限', unit: 'MB', min: 1, max: maxMb, recommended: 100 },
    { key: 'min_free_disk_mb', label: '最低预留磁盘空间', unit: 'MB', min: 64, max: maxMb, recommended: 1024 },
  ] },
]
const fields = groups.flatMap((group) => group.fields)
const switches = [
  { key: 'download_author_avatar', title: '保存作者头像快照', recommended: true },
  { key: 'download_video_audio_track', title: '为视频额外保存独立音轨', recommended: false },
] as const
type SettingsDraft = Partial<Record<NumericKey, string> & Pick<RuntimeSettings, typeof switches[number]['key']>>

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
  const dirty = Object.keys(patch).length > 0 || fields.some(({ key }) => draft[key] === '')
  const ordered = Number(numericValue('request_delay_max_sec')) >= Number(numericValue('request_delay_min_sec'))
  const valid = ordered && fields.every(({ key, decimal, min, max }) => {
    const input = numericValue(key)
    const value = Number(input)
    return Boolean(input) && (decimal ? Number.isFinite(value) : Number.isSafeInteger(value)) && value >= min && (max === undefined || value <= max)
  })
  function recommend() {
    const values: SettingsDraft = {}
    for (const { key, recommended } of fields) values[key] = String(recommended)
    for (const { key, recommended } of switches) values[key] = recommended
    setDraft(values)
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
    <h2 id="download-settings-title">下载与限速</h2>
    {groups.map((group) => <fieldset className="stack settings-group" key={group.title} disabled={action.pending}>
      <legend>{group.title}</legend>
      <div className="field-grid">
        {group.fields.map(({ key, label, unit, min, max, decimal, recommended }) => key === 'download_concurrency'
          ? <div className="field" key={key}><span>{label}</span>
            <div className="segmented options fit" role="group" aria-label={label}>
              {[1, 2, 3, 4].map((count) => <button key={count} type="button" aria-pressed={numericValue(key) === String(count)}
                className={numericValue(key) === String(count) ? 'selected' : ''}
                onClick={() => setDraft({ ...draft, [key]: String(count) })}>{count}{count === 2 && '（推荐）'}</button>)}</div>
          </div> : <label className="field" key={key}>{label}{unit && `（${unit}）`}
            <input type="number" required value={numericValue(key)} min={min} max={max} step={decimal ? 'any' : 1}
              onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} /><small className="muted">低风控推荐值 {recommended}{unit && ` ${unit}`}</small>
          </label>)}
      </div>
      {group === groups[0] && !ordered && <p className="notice tone-warn" role="alert">最大请求延迟必须大于或等于最小请求延迟。</p>}
      {group === groups[1] && stats.data && <p className="muted">可用空间 · /library <Bytes value={stats.data.library_free_bytes} /> · /data <Bytes value={stats.data.data_free_bytes} /></p>}
    </fieldset>)}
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

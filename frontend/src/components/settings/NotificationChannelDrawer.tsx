import { BellRing, Eye, EyeOff, LockKeyhole, MessageCircle, MessagesSquare, Send, Webhook } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '../../api/client'
import { notifications } from '../../api/notifications'
import type { NotificationChannelType, NotificationChannelView, NotificationConfigPatch } from '../../api/notifications'
import type { EventCategory, EventLevel } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { eventCategoryLabels, levelLabels, notificationErrorText } from '../../utils/labels'
import { AccountSelect } from '../AccountSelect'
import { useVault } from '../Layout/VaultProvider'
import { Dialog, ErrorNotice, Pill } from '../ui'
import { useNotificationTest } from './useNotificationTest'

export const channelTypes = {
  webhook: { label: 'Webhook', icon: Webhook, target: 'url' },
  bark: { label: 'Bark', icon: BellRing, target: 'device_key' },
  telegram: { label: 'Telegram', icon: Send, target: 'chat_id' },
  feishu: { label: '飞书', icon: MessageCircle, target: 'webhook_url' },
  wecom: { label: '企业微信', icon: MessagesSquare, target: 'webhook_url' },
} as const

const levels = Object.keys(levelLabels) as EventLevel[]
const categories = Object.keys(eventCategoryLabels) as EventCategory[]
const defaultLevels: EventLevel[] = ['warning', 'error']
const defaultCategories: EventCategory[] = ['auth', 'verification', 'sync', 'download']
const mask = '••••••••'
type SecretName = 'url' | 'signing_secret' | 'authorization' | 'device_key' | 'server_url' | 'group' | 'sound' | 'icon'
  | 'bot_token' | 'chat_id' | 'api_base_url' | 'webhook_url'
type Clearable = 'signing_secret' | 'authorization'
type ConfigDraft = Partial<Record<SecretName, string>> & {
  clear_signing_secret?: boolean
  clear_authorization?: boolean
  level?: NotificationConfigPatch['level']
  message_thread_id?: string
  clear_message_thread_id?: boolean
  disable_notification?: '' | 'true' | 'false'
}
type SecretSpec = { name: SecretName; label: string; required?: boolean; placeholder?: string; maxLength?: number; clear?: Clearable }
type FieldsDraft = {
  name?: string; enabled?: boolean; levels?: EventLevel[]; categories?: EventCategory[]; cooldown?: string
  scope?: { single: boolean; id?: number }
}

export function hasNotificationField(channel: NotificationChannelView, name: string) {
  return channel.config_meta[`has_${name}`] === true
}

function SecretField({ spec, channel, repairing, value, setValue, clear, setClear }: {
  spec: SecretSpec; channel?: NotificationChannelView; repairing: boolean; value: string; setValue: (value: string) => void
  clear: boolean; setClear: (value: boolean) => void
}) {
  const [visible, setVisible] = useState(false)
  const id = useId()
  const saved = channel && !repairing && hasNotificationField(channel, spec.name)
  return <div className="stack tight">
    <label className="row wrap" htmlFor={id}>{spec.label}{saved && <Pill>已保存 <code>{mask}</code></Pill>}</label>
    <div className="secret-input">
      <input id={id} data-notification-secret type={visible && !clear ? 'text' : 'password'} value={value}
        autoComplete="off" spellCheck={false} autoCapitalize="off" autoCorrect="off" required={spec.required && !saved}
        maxLength={spec.maxLength} disabled={clear} placeholder={saved ? '已保存（留空保持不变）' : spec.placeholder}
        onChange={(event) => setValue(event.target.value)} />
      <button className="button icon-button flat" type="button" aria-label={`${visible ? '隐藏' : '显示'}${spec.label}`}
        aria-pressed={visible} disabled={clear} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={16} /> : <Eye size={16} />}</button>
    </div>
    {channel && spec.clear && <label className="checkbox"><input type="checkbox" checked={clear}
      onChange={(event) => { setVisible(false); setClear(event.target.checked) }} />清除已保存的{spec.label}</label>}
  </div>
}

export function NotificationChannelDrawer({ channel, close, onSaved }: {
  channel?: NotificationChannelView; close: () => void; onSaved: (channel: NotificationChannelView) => void
}) {
  const { nonArchivedAccounts, accountMap } = useVault()
  const [kind, setKind] = useState<NotificationChannelType>(channel?.channel_type ?? 'webhook')
  const [draft, setDraft] = useState<FieldsDraft>({})
  const [config, setConfig] = useState<ConfigDraft>({})
  const [repairConfig, setRepairConfig] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const request = useRef<AbortController | null>(null)
  const action = useAction()
  const test = useNotificationTest(channel?.id)
  useEffect(() => {
    const element = form.current
    return () => {
      request.current?.abort()
      element?.querySelectorAll<HTMLInputElement>('[data-notification-secret]').forEach((field) => { field.value = '' })
    }
  }, [])
  const name = draft.name ?? channel?.name ?? ''
  const enabled = draft.enabled ?? channel?.enabled ?? true
  const selectedLevels = draft.levels ?? channel?.levels ?? defaultLevels
  const selectedCategories = draft.categories ?? channel?.categories ?? defaultCategories
  const { single: singleAccount, id: accountId } = draft.scope ?? { single: channel?.account_id != null, id: channel?.account_id ?? undefined }
  const cooldown = draft.cooldown ?? String(channel?.cooldown_seconds ?? 300)
  const boundAccount = channel?.account_id != null ? accountMap.get(channel.account_id) : undefined
  const accountOptions = boundAccount?.is_archived ? [...nonArchivedAccounts, boundAccount] : nonArchivedAccounts
  const repairing = repairConfig || test.result?.code === 'CHANNEL_CONFIG_CORRUPT'
  const scopeId = singleAccount ? accountId : undefined
  const configDirty = Object.values(config).some((value) => value !== undefined && value !== '' && value !== false)
  const seconds = Number(cooldown)
  const levelsChanged = channel && (selectedLevels.length !== channel.levels.length
    || selectedLevels.some((level) => !channel.levels.includes(level)))
  const categoriesChanged = channel && (selectedCategories.length !== channel.categories.length
    || selectedCategories.some((category) => !channel.categories.includes(category)))
  const fields = { name: name.trim(), enabled, levels: selectedLevels, categories: selectedCategories,
    account_id: scopeId ?? null, cooldown_seconds: seconds }
  const patch = channel && {
    ...(fields.name !== channel.name && { name: fields.name }),
    ...(enabled !== channel.enabled && { enabled }),
    ...(levelsChanged && { levels: selectedLevels }),
    ...(categoriesChanged && { categories: selectedCategories }),
    ...(fields.account_id !== channel.account_id && { account_id: fields.account_id }),
    ...(seconds !== channel.cooldown_seconds && { cooldown_seconds: seconds }),
  }
  const dirty = !patch || Object.keys(patch).length > 0 || configDirty || cooldown === '' || (singleAccount && scopeId === undefined)
  const threadInput = config.message_thread_id ?? ''
  const threadId = /^[0-9]{1,19}$/.test(threadInput) ? BigInt(threadInput) : undefined
  const valid = Boolean(name.trim() && cooldown && selectedLevels.length && selectedCategories.length)
    && (!singleAccount || accountId !== undefined)
    && Number.isInteger(seconds) && seconds >= 0 && seconds <= 86400
    && (!threadInput || (threadId !== undefined && threadId > 0n && threadId < 2n ** 63n))
  const busy = action.pending || test.pending

  function changeFields(changes: FieldsDraft) {
    setDraft((current) => ({ ...current, ...changes }))
  }
  function scrub() {
    request.current?.abort()
    test.abort()
    setConfig({})
  }
  function dismiss() { scrub(); close() }
  function field(spec: SecretSpec) {
    const clear = spec.clear ? `clear_${spec.clear}` as const : undefined
    return <SecretField key={`${kind}:${spec.name}`} spec={spec} channel={channel} repairing={repairing} value={config[spec.name] ?? ''}
      setValue={(value) => setConfig((current) => ({ ...current, [spec.name]: value }))}
      clear={Boolean(clear && config[clear])} setClear={(value) => {
        if (clear) setConfig((current) => ({ ...current, [clear]: value, [spec.name]: '' }))
      }} />
  }
  function save() {
    if (!dirty || !valid || busy) return
    void action.run(async () => {
      const controller = new AbortController()
      request.current = controller
      const { message_thread_id, clear_message_thread_id, disable_notification, ...strings } = config
      const secrets: NotificationConfigPatch = {}
      for (const [key, value] of Object.entries(strings)) {
        if (value !== '' && value !== false && value !== undefined) Object.assign(secrets, { [key]: value })
      }
      if (clear_message_thread_id) secrets.message_thread_id = null
      else if (message_thread_id && threadId !== undefined) secrets.message_thread_id = threadId
      if (disable_notification) secrets.disable_notification = disable_notification === 'true'
      try {
        const result = channel
          ? await notifications.patch(channel.id, { ...patch, ...(configDirty && { config: secrets }) }, controller.signal)
          : await notifications.create(kind === 'webhook'
            ? { ...fields, channel_type: kind, config: { ...secrets, url: secrets.url ?? '' } }
            : kind === 'bark' ? { ...fields, channel_type: kind, config: { ...secrets, device_key: secrets.device_key ?? '' } }
              : kind === 'telegram' ? { ...fields, channel_type: kind, config: { ...secrets, bot_token: secrets.bot_token ?? '', chat_id: secrets.chat_id ?? '' } }
                : { ...fields, channel_type: kind, config: { ...secrets, webhook_url: secrets.webhook_url ?? '' } }, controller.signal)
        if (!controller.signal.aborted) {
          scrub()
          onSaved(result)
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          if (error instanceof ApiError && error.code === 'CHANNEL_CONFIG_CORRUPT') setRepairConfig(true)
          throw error
        }
      }
    })
  }
  return <Dialog title={channel ? '编辑告警推送通道' : '添加告警推送通道'} className="drawer notification-drawer"
    onClose={dismiss} dismissible={!action.pending}>
    <form ref={form} className="dialog-body stack" autoComplete="off" onSubmit={(event) => { event.preventDefault(); save() }}>
      <div className="notice tone-ok"><LockKeyhole size={17} /><span>凭据在服务端加密保存。推送内容仅包含脱敏的告警摘要。</span></div>
      <fieldset className="stack settings-group" disabled={busy}><legend>基础信息</legend>
        <label className="field">通道名称<input autoFocus required maxLength={128} value={name} onChange={(event) => changeFields({ name: event.target.value })} /></label>
        {channel ? <Pill className="fit">{channelTypes[kind].label}</Pill> : <div className="notification-types" role="group" aria-label="通道类型">
          {Object.entries(channelTypes).map(([key, { icon: Icon, label }]) => <button className={`button ${kind === key ? 'selected' : ''}`}
            type="button" aria-pressed={kind === key} key={key} onClick={() => {
              if (key === kind) return
              scrub()
              action.setError(undefined)
              setKind(key as NotificationChannelType)
            }}><Icon size={17} />{label}</button>)}
        </div>}
        <label className="row"><input className="switch" type="checkbox" role="switch" checked={enabled}
          onChange={(event) => changeFields({ enabled: event.target.checked })} />启用通道</label>
      </fieldset>
      <fieldset className="stack settings-group" key={kind} disabled={busy}><legend>目标与凭据</legend>
        {kind === 'webhook' && <>
          {field({ name: 'url', label: 'Webhook URL', required: true, maxLength: 2048 })}
          {field({ name: 'signing_secret', label: '签名密钥', maxLength: 512, clear: 'signing_secret' })}
          {field({ name: 'authorization', label: 'Authorization 请求头', maxLength: 1024, clear: 'authorization' })}
        </>}
        {kind === 'bark' && <>
          {field({ name: 'device_key', label: '设备密钥', required: true, maxLength: 256 })}
          {field({ name: 'server_url', label: '服务地址', maxLength: 1024, placeholder: 'https://api.day.app' })}
          <details className="inline-details"><summary>进阶设置</summary><div className="stack">
            {field({ name: 'group', label: '分组', placeholder: 'dy-vault' })}
            {field({ name: 'sound', label: '提示音' })}
            {field({ name: 'icon', label: '图标 URL', maxLength: 2048 })}
            <label className="field">通知优先级<select value={config.level ?? ''} onChange={(event) =>
              setConfig({ ...config, level: (event.target.value || undefined) as ConfigDraft['level'] })}>
              <option value="">{channel ? '保持已保存设置' : '服务默认值'}</option>
              <option value="active">普通</option><option value="timeSensitive">时效性</option>
              <option value="passive">被动</option><option value="critical">重要</option>
            </select></label>
          </div></details>
        </>}
        {kind === 'telegram' && <>
          {field({ name: 'bot_token', label: 'Bot Token', required: true, maxLength: 149 })}
          {field({ name: 'chat_id', label: '聊天 ID', required: true, maxLength: 65 })}
          <details className="inline-details"><summary>进阶设置</summary><div className="stack">
            {field({ name: 'api_base_url', label: 'API 服务地址', maxLength: 1024, placeholder: 'https://api.telegram.org' })}
            <label className="field">话题 ID<input type="text" inputMode="numeric" pattern="[0-9]{1,19}" maxLength={19} value={threadInput}
              disabled={config.clear_message_thread_id}
              placeholder={channel ? '留空保持不变' : undefined}
              onChange={(event) => setConfig({ ...config, message_thread_id: event.target.value })} />
              {threadInput && (!threadId || threadId >= 2n ** 63n) && <small className="text-danger">请输入有效的正整数话题 ID。</small>}
            </label>
            {channel && <label className="checkbox"><input type="checkbox" checked={Boolean(config.clear_message_thread_id)}
              onChange={(event) => setConfig({ ...config, clear_message_thread_id: event.target.checked, message_thread_id: '' })} />清除已保存的话题 ID</label>}
            <label className="field">静默推送<select value={config.disable_notification ?? ''}
              onChange={(event) => setConfig({ ...config, disable_notification: event.target.value as ConfigDraft['disable_notification'] })}>
              <option value="">{channel ? '保持已保存设置' : '服务默认值'}</option>
              <option value="true">开启</option><option value="false">关闭</option>
            </select></label>
          </div></details>
        </>}
        {(kind === 'feishu' || kind === 'wecom') && field({ name: 'webhook_url', label: 'Webhook URL', required: true, maxLength: 2048 })}
        {kind === 'feishu' && field({ name: 'signing_secret', label: '签名密钥', maxLength: 256, clear: 'signing_secret' })}
      </fieldset>
      <fieldset className="stack settings-group" disabled={busy}><legend>触发条件</legend>
        <fieldset className="stack tight"><legend>事件级别（至少一项）</legend>
          <div className="row wrap">{levels.map((level) => <label className="checkbox" key={level}>
            <input type="checkbox" checked={selectedLevels.includes(level)} onChange={(event) => changeFields({ levels: event.target.checked
              ? [...selectedLevels, level] : selectedLevels.filter((item) => item !== level) })} />{levelLabels[level]}
          </label>)}</div>
          {selectedLevels.length === 0 && <small className="text-danger" role="alert">请至少选择一个事件级别。</small>}
        </fieldset>
        <fieldset className="stack tight"><legend>事件类别（至少一项）</legend>
          <div className="row wrap">
            <button className={`button small ${selectedCategories.length === categories.length ? 'selected' : ''}`} type="button"
              onClick={() => changeFields({ categories })}>全部类别</button>
            <button className="button small" type="button" onClick={() => {
              if (!selectedCategories.length || selectedCategories.length === categories.length) changeFields({ categories: defaultCategories })
              document.getElementById('notification-category-options')?.querySelector('input')?.focus()
            }}>指定类别</button>
          </div>
          <div className="row wrap" id="notification-category-options">{categories.map((category) => <label className="checkbox" key={category}>
            <input type="checkbox" checked={selectedCategories.includes(category)} onChange={(event) => changeFields({ categories: event.target.checked
              ? [...selectedCategories, category] : selectedCategories.filter((item) => item !== category) })} />{eventCategoryLabels[category]}
          </label>)}</div>
          {selectedCategories.length === 0 && <small className="text-danger" role="alert">请至少选择一个事件类别。</small>}
        </fieldset>
        <label className="field">监听账号范围<select value={singleAccount ? 'single' : 'all'}
          onChange={(event) => changeFields({ scope: { single: event.target.value === 'single', id: accountId } })}>
          <option value="all">全部账号与全局事件</option><option value="single" disabled={!accountOptions.length && !singleAccount}>指定账号</option>
        </select></label>
        {singleAccount && <AccountSelect accounts={accountOptions} value={accountId} label="监听账号"
          onChange={(id) => changeFields({ scope: { single: true, id } })} />}
        <label className="field">冷却时间（秒）<input type="number" min={0} max={86400} step={1} required value={cooldown}
          onChange={(event) => changeFields({ cooldown: event.target.value })} /></label>
        <div className="row wrap">{[0, 60, 300, 1800].map((value) => <button className="button small" key={value} type="button"
          onClick={() => changeFields({ cooldown: String(value) })}>{value}s</button>)}</div>
      </fieldset>
      <ErrorNotice error={action.error} formatError={notificationErrorText} />
      {test.result && <p className={`notice tone-${test.result.ok ? 'ok' : 'danger'}`} role="status">{test.result.message}</p>}
      <div className="spread wrap">
        <div className="stack tight"><button className="button" type="button" disabled={!channel || dirty || busy}
          onClick={() => void test.run()}>{test.pending ? '正在测试…' : '测试推送'}</button>
          {(!channel || dirty) && <small className="muted">请先保存后再测试</small>}</div>
        <div className="actions"><button className="button" type="button" onClick={dismiss} disabled={action.pending}>关闭</button>
          <button className="button primary" type="submit" disabled={!valid || !dirty || busy}>{action.pending ? '正在保存…' : '保存通道'}</button></div>
      </div>
    </form>
  </Dialog>
}

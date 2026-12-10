import { request } from './client'
import type { EventCategory, EventLevel, JsonObject } from './types'

export type NotificationChannelType = 'webhook' | 'bark' | 'telegram' | 'feishu' | 'wecom'
type WebhookConfig = { url: string; signing_secret?: string; authorization?: string; clear_signing_secret?: boolean; clear_authorization?: boolean }
type BarkConfig = { device_key: string; server_url?: string; group?: string; sound?: string; icon?: string; level?: 'active' | 'timeSensitive' | 'passive' | 'critical' }
type TelegramConfig = { bot_token: string; chat_id: string; api_base_url?: string; message_thread_id?: bigint | null; disable_notification?: boolean }
type FeishuConfig = { webhook_url: string; signing_secret?: string; clear_signing_secret?: boolean }
type WecomConfig = { webhook_url: string }

type ConfigByType = {
  webhook: WebhookConfig; bark: BarkConfig; telegram: TelegramConfig; feishu: FeishuConfig; wecom: WecomConfig
}
export type NotificationConfigPatch = Partial<WebhookConfig & BarkConfig & TelegramConfig & FeishuConfig & WecomConfig>

interface NotificationFields {
  name: string
  enabled: boolean
  levels: EventLevel[]
  categories: EventCategory[]
  account_id: number | null
  cooldown_seconds: number
}

export interface NotificationChannelView extends NotificationFields {
  id: number
  channel_type: NotificationChannelType
  config_meta: JsonObject
  last_attempt_at: string | null
  last_sent_at: string | null
  last_status: 'succeeded' | 'failed' | null
  last_error_code: string | null
  last_error: string | null
  consecutive_failures: number
  created_at: string
  updated_at: string
}

export type NotificationChannelPatch = Partial<NotificationFields> & { config?: NotificationConfigPatch | null }
export type NotificationChannelCreate = {
  [K in NotificationChannelType]: Pick<NotificationFields, 'name'> & Partial<NotificationFields>
    & { channel_type: K; config: ConfigByType[K] }
}[NotificationChannelType]

interface NotificationTestResult {
  ok: boolean
  error_code: string | null
  message: string
  sent_at: string | null
}

function channelBody(input: NotificationChannelCreate | NotificationChannelPatch) {
  const { config, ...fields } = input
  if (!config || !('message_thread_id' in config) || typeof config.message_thread_id !== 'bigint') return input
  const { message_thread_id, ...otherConfig } = config
  // Telegram topic IDs are JSON integers, including values outside JavaScript's safe number range.
  const configEntries = JSON.stringify(otherConfig).slice(1, -1)
  const configJson = `{${configEntries ? configEntries + ',' : ''}"message_thread_id":${message_thread_id}}`
  const fieldEntries = JSON.stringify(fields).slice(1, -1)
  return `{${fieldEntries ? fieldEntries + ',' : ''}"config":${configJson}}`
}

const endpoint = '/notification-channels'
export const notifications = {
  list: (signal?: AbortSignal) => request<NotificationChannelView[]>(endpoint, signal),
  create: (data: NotificationChannelCreate, signal?: AbortSignal) => request<NotificationChannelView>(endpoint, signal, 'POST', channelBody(data)),
  patch: (id: number, data: NotificationChannelPatch, signal?: AbortSignal) =>
    request<NotificationChannelView>(`${endpoint}/${id}`, signal, 'PATCH', channelBody(data)),
  remove: (id: number) => request<void>(`${endpoint}/${id}`, undefined, 'DELETE'),
  test: (id: number, signal?: AbortSignal) => request<NotificationTestResult>(`${endpoint}/${id}/test`, signal, 'POST'),
}

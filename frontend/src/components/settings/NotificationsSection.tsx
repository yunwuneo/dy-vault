import { Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { notifications } from '../../api/notifications'
import type { NotificationChannelView } from '../../api/notifications'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { invalidate, invalidateSoon, onStream } from '../../stores/updates'
import { accountLabel } from '../../utils/accounts'
import { eventCategoryLabels, levelLabels, notificationErrorText } from '../../utils/labels'
import { Disclosure } from '../Disclosure'
import { useVault } from '../Layout/VaultProvider'
import { Dialog, ErrorNotice, Pill, Time } from '../ui'
import { channelTypes, hasNotificationField, NotificationChannelDrawer } from './NotificationChannelDrawer'
import { useNotificationTest } from './useNotificationTest'

function NotificationCard({ channel, edit, remove, onChange }: {
  channel: NotificationChannelView; edit: () => void; remove: () => void; onChange: (updated: NotificationChannelView) => void
}) {
  const { accountMap } = useVault()
  const action = useAction()
  const test = useNotificationTest(channel.id)
  const { icon: Icon, label, target } = channelTypes[channel.channel_type]
  const account = channel.account_id === null ? undefined : accountMap.get(channel.account_id)
  const scope = account ? accountLabel(account) + (account.is_archived ? ' · 已归档' : '')
    : channel.account_id === null ? '全部账号' : `账号 #${channel.account_id}`
  const categories = channel.categories.length === Object.keys(eventCategoryLabels).length
    ? '全部类别' : channel.categories.map((category) => eventCategoryLabels[category]).join('、') || '无类别'
  const levels = channel.levels.map((level) => levelLabels[level]).join('、') || '无级别'
  const lastAttempt = channel.last_attempt_at ?? channel.last_sent_at
  const busy = test.pending || action.pending
  return <article className="notification-card stack tight">
    <div className="spread wrap">
      <div className="row wrap"><Icon size={17} /><h3 className="break-text">{channel.name}</h3><small className="subtle">{label}</small></div>
      <label className="row"><input className="switch" type="checkbox" role="switch" checked={channel.enabled}
        aria-label={`启用 ${channel.name}`} disabled={busy} onChange={(event) => {
          const enabled = event.target.checked
          void action.run(async () => onChange(await notifications.patch(channel.id, { enabled })))
        }} />{channel.enabled ? '已启用' : '已停用'}</label>
    </div>
    <p className="subtle break-text" title={channel.account_id === null ? '包含全局事件' : undefined}>
      {levels} · {categories} · {scope} · 冷却 {channel.cooldown_seconds} 秒
      {!hasNotificationField(channel, target) && <span className="text-warn"> · 未配置目标</span>}
    </p>
    <div className="spread wrap">
      <div className="row wrap">
        {channel.last_status === 'succeeded' ? <small className="row muted tone-ok">
          <i className="status-dot" aria-hidden="true" /><span>推送成功{lastAttempt && <> · <Time value={lastAttempt} mode="relative" /></>}</span>
        </small> : channel.last_status === 'failed' ? <><Pill tone="danger">推送失败</Pill>
          <small className="muted"><Time value={lastAttempt} mode="relative" /></small></> : <small className="muted">尚未推送</small>}
      </div>
      <div className="row wrap">
        <button type="button" className="button small" disabled={busy} onClick={() => void test.run()}>{test.pending ? '正在测试…' : '测试推送'}</button>
        <button type="button" className="button small" disabled={busy} onClick={edit}>编辑</button>
        <button type="button" className="button small" disabled={busy} onClick={remove}>删除</button>
      </div>
    </div>
    {(channel.last_error || channel.last_error_code) && <Disclosure variant="ghost" title="查看最近推送错误" lazy>
      <div className="stack tight break-text">
        {channel.last_error_code && <code>{channel.last_error_code}</code>}<p>{notificationErrorText(channel.last_error_code, channel.last_error ?? '推送失败')}</p>
        {channel.consecutive_failures > 1 && <small className="muted">连续失败 {channel.consecutive_failures} 次</small>}
      </div>
    </Disclosure>}
    {test.result && <p className={`notice tone-${test.result.ok ? 'ok' : 'danger'}`} role="status">{test.result.message}</p>}
    <ErrorNotice error={action.error} formatError={notificationErrorText} />
  </article>
}

function DeleteChannel({ channel, close, onDeleted }: { channel: NotificationChannelView; close: () => void; onDeleted: () => void }) {
  const action = useAction()
  return <Dialog title="删除告警通道" onClose={close} dismissible={!action.pending}>
    <div className="dialog-body stack">
      <p>确认删除「{channel.name}」及其加密配置？</p>
      <ErrorNotice error={action.error} formatError={notificationErrorText} />
      <div className="actions">
        <button type="button" className="button" disabled={action.pending} onClick={close}>取消</button>
        <button type="button" className="button danger" disabled={action.pending} onClick={() => void action.run(async () => {
          await notifications.remove(channel.id)
          onDeleted()
        })}>确认删除</button>
      </div>
    </div>
  </Dialog>
}

export function NotificationsSection() {
  const { notify } = useVault()
  const rows = useResource('notification-channels', notifications.list, 'notifications')
  const [editing, setEditing] = useState<number | 'new'>()
  const [deleting, setDeleting] = useState<NotificationChannelView>()
  const channels = rows.data ?? []
  const editedChannel = typeof editing === 'number' ? channels.find(({ id }) => id === editing) : undefined
  const enabledCount = channels.filter(({ enabled }) => enabled).length
  const hasEnabledChannels = enabledCount > 0
  useEffect(() => {
    if (!hasEnabledChannels) return
    const unsubscribe = onStream('event.created', () => invalidateSoon('notifications', 4000))
    const refresh = setInterval(() => {
      if (!document.hidden) invalidate('notifications')
    }, 30_000)
    return () => {
      unsubscribe()
      clearInterval(refresh)
    }
  }, [hasEnabledChannels])
  function onChange(updated: NotificationChannelView) {
    rows.mutate((current) => current.some(({ id }) => id === updated.id)
      ? current.map((channel) => channel.id === updated.id ? updated : channel) : [...current, updated])
    rows.reload()
  }
  return <section className="panel stack" id="notifications" aria-labelledby="notifications-title">
    <div className="panel-heading">
      <div className="row wrap"><h2 id="notifications-title">告警推送</h2>{rows.data && <span className="heading-meta tabular-nums">已启用 {enabledCount}/{channels.length}</span>}</div>
      <button type="button" className="button small" onClick={() => setEditing('new')}><Plus size={15} />添加通道</button>
    </div>
    {rows.loading && <p className="muted" role="status">正在读取推送通道…</p>}
    <ErrorNotice error={rows.error} retry={rows.reload} formatError={notificationErrorText} />
    {rows.data?.length === 0 && <p className="panel-empty">添加通道后可接收脱敏告警。</p>}
    {channels.map((channel) => <NotificationCard key={channel.id} channel={channel} edit={() => setEditing(channel.id)}
      remove={() => setDeleting(channel)} onChange={onChange} />)}
    {(editing === 'new' || editedChannel) && <NotificationChannelDrawer key={editing}
      channel={editedChannel} close={() => setEditing(undefined)} onSaved={(channel) => {
        onChange(channel)
        setEditing(undefined)
        notify('推送通道已保存')
      }} />}
    {deleting && <DeleteChannel channel={deleting} close={() => setDeleting(undefined)} onDeleted={() => {
      rows.mutate((current) => current.filter(({ id }) => id !== deleting.id))
      rows.reload()
      setDeleting(undefined)
      notify('推送通道已删除')
    }} />}
  </section>
}

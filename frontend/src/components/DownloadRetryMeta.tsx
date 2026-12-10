import { Clock } from 'lucide-react'
import { useEffect } from 'react'
import type { AssetView, DownloadView } from '../api/types'
import { useCountdown } from '../hooks/useCountdown'
import { invalidateSoon } from '../stores/updates'
import { formatDuration, formatFutureCountdown } from '../utils/format'
import { assetStatusLabels, downloadLabels, statusTone } from '../utils/labels'
import { Pill } from './ui'

type RetryData = Pick<AssetView, 'retry_state' | 'next_retry_at' | 'attempt_count' | 'max_attempts' | 'retry_scheduled' | 'error_code'>
  & { status: AssetView['status'] | DownloadView['status'] }

export function getDownloadVisualState(item: RetryData, now = Date.now()) {
  if (item.status === 'running' || item.status === 'downloading') return 'running'
  if (item.retry_state === 'paused_account' || item.retry_state === 'exhausted' || item.retry_state === 'non_retryable') return item.retry_state
  if (item.retry_state === 'scheduled') return 'scheduled'
  if ((item.status === 'failed' || item.status === 'url_expired')
    && (item.retry_scheduled || Date.parse(item.next_retry_at ?? '') > now)) return 'scheduled'
  return item.status
}

export function DownloadRetryMeta({ item, workId }: { item: RetryData; workId: number }) {
  const state = getDownloadVisualState(item)
  const until = state === 'scheduled' ? Date.parse(item.next_retry_at ?? '') || 0 : 0
  const remaining = useCountdown(until, true)
  useEffect(() => {
    if (until && remaining === 0) {
      invalidateSoon('downloads', 2000)
      invalidateSoon(`work:${workId}`, 2000)
    }
  }, [remaining, until, workId])
  const expired = item.status === 'url_expired' || item.error_code === 'DOWNLOAD_URL_EXPIRED'
  const attempts = item.attempt_count != null && item.max_attempts != null
    && (item.attempt_count > 1 || !['queued', 'succeeded', 'ready', 'running', 'pending', 'canceled'].includes(state))
    ? <small className="muted tabular-nums">第 {item.attempt_count}/{item.max_attempts} 次</small> : null
  if (state === 'scheduled') {
    const duration = formatDuration(remaining * 1000) || '00:00'
    const countdown = remaining >= 3600 ? duration.padStart(8, '0') : duration
    return <div className="row wrap retry-meta">
      <Pill tone="warn" title={`${formatFutureCountdown(remaining)}${expired ? '，届时会刷新链接' : ''}`}>
        <Clock size={13} />待重试{until > 0 && ` · ${countdown}`}
      </Pill>{attempts}
    </div>
  }
  if (state === 'paused_account') return <div className="row wrap retry-meta"><Pill className="dashed">等待账号恢复</Pill>{attempts}</div>
  if (state === 'exhausted') return <div className="row wrap retry-meta"><Pill tone="danger">已耗尽重试</Pill>{attempts}</div>
  if (state === 'running') return <div className="row wrap retry-meta">
    <Pill tone="progress"><i className="status-dot pulse" />下载中</Pill>{attempts}
  </div>
  if (state === 'non_retryable' || state === 'failed' || state === 'url_expired') return <div className="row wrap retry-meta">
    <Pill tone={expired ? 'warn' : 'danger'}>{expired ? '链接已过期' : '失败'}</Pill>{attempts}
  </div>
  return <div className="row wrap retry-meta">
    <Pill tone={statusTone(item.status)} dot>{(downloadLabels as Record<string, string>)[item.status]
      ?? (assetStatusLabels as Record<string, string>)[item.status]}</Pill>{attempts}
  </div>
}

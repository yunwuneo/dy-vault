import { useSyncExternalStore } from 'react'
import type { DownloadProgress } from '../api/types'

interface Progress extends DownloadProgress {
  sampleAt: number
  bytesPerSec: number | null
}

const byTask = new Map<number, Progress>()
const byAsset = new Map<number, Progress>()
const byWork = new Map<number, Progress>()
const subscribers = new EventTarget()
type DownloadsSummary = { count: number; bytesDownloaded: number; bytesTotal: number | null; bytesPerSec: number }
const EMPTY_SUMMARY: DownloadsSummary = { count: 0, bytesDownloaded: 0, bytesTotal: null, bytesPerSec: 0 }
const summaries = new Map<number | undefined, DownloadsSummary>()

function invalidateSummaries(accountId: number | null | undefined, previousAccountId?: number | null) {
  summaries.delete(undefined)
  if (accountId != null) summaries.delete(accountId)
  if (previousAccountId != null) summaries.delete(previousAccountId)
  notify('summary')
}

function getSummary(accountId?: number) {
  const cached = summaries.get(accountId)
  if (cached) return cached
  const summary: DownloadsSummary = { count: 0, bytesDownloaded: 0, bytesTotal: 0, bytesPerSec: 0 }
  for (const progress of byTask.values()) {
    if (accountId !== undefined && progress.account_id !== accountId) continue
    summary.count += 1
    summary.bytesDownloaded += progress.bytes_downloaded
    summary.bytesPerSec += progress.bytesPerSec ?? 0
    summary.bytesTotal = summary.bytesTotal === null || progress.bytes_total === null ? null : summary.bytesTotal + progress.bytes_total
  }
  if (summary.count === 0) return EMPTY_SUMMARY
  summaries.set(accountId, summary)
  return summary
}

function subscribeToSummary(callback: () => void) {
  subscribers.addEventListener('summary', callback)
  return () => subscribers.removeEventListener('summary', callback)
}

export function useActiveDownloadsSummary(accountId?: number | null) {
  return useSyncExternalStore(subscribeToSummary, () => getSummary(accountId ?? undefined))
}

function notify(key: string) {
  subscribers.dispatchEvent(new Event(key))
}

export const downloadProgressStore = {
  update(data: DownloadProgress) {
    const previous = byTask.get(data.task_id)
    const sampleAt = performance.now()
    const delta = data.bytes_downloaded - (previous?.bytes_downloaded ?? 0)
    const elapsed = previous ? (sampleAt - previous.sampleAt) / 1000 : 0
    const rate = elapsed >= 0.4 && delta >= 0 ? delta / elapsed : null
    const bytesPerSec = rate === null ? previous?.bytesPerSec ?? null
      : previous?.bytesPerSec == null ? rate : 0.35 * rate + 0.65 * previous.bytesPerSec
    const progress = { ...data, sampleAt, bytesPerSec }
    byTask.set(data.task_id, progress)
    byWork.set(data.work_id, progress)
    byAsset.set(data.asset_id, progress)
    notify(`task:${data.task_id}`)
    notify(`work:${data.work_id}`)
    notify(`asset:${data.asset_id}`)
    invalidateSummaries(data.account_id, previous?.account_id)
  },
  remove(taskId: number) {
    const progress = byTask.get(taskId)
    if (!progress) return
    byTask.delete(taskId)
    notify(`task:${taskId}`)
    if (byAsset.get(progress.asset_id)?.task_id === taskId) {
      const replacement = Array.from(byTask.values()).find((item) => item.asset_id === progress.asset_id)
      if (replacement) byAsset.set(progress.asset_id, replacement)
      else byAsset.delete(progress.asset_id)
      notify(`asset:${progress.asset_id}`)
    }
    if (byWork.get(progress.work_id)?.task_id === taskId) {
      const replacement = Array.from(byTask.values()).find((item) => item.work_id === progress.work_id)
      if (replacement) byWork.set(progress.work_id, replacement)
      else byWork.delete(progress.work_id)
      notify(`work:${progress.work_id}`)
    }
    invalidateSummaries(progress.account_id)
  },
  clear() {
    if (byTask.size === 0) return
    const taskIds = [...byTask.keys()]
    const workIds = [...byWork.keys()]
    const assetIds = [...byAsset.keys()]
    byTask.clear()
    byWork.clear()
    byAsset.clear()
    summaries.clear()
    for (const id of taskIds) notify(`task:${id}`)
    for (const id of workIds) notify(`work:${id}`)
    for (const id of assetIds) notify(`asset:${id}`)
    notify('summary')
  },
}

function useProgress(kind: 'task' | 'work' | 'asset', id: number) {
  return useSyncExternalStore((callback) => {
    const key = `${kind}:${id}`
    subscribers.addEventListener(key, callback)
    return () => subscribers.removeEventListener(key, callback)
  }, () => (kind === 'task' ? byTask : kind === 'work' ? byWork : byAsset).get(id))
}

export const useTaskProgress = (id: number) => useProgress('task', id)
export const useWorkProgress = (id: number) => useProgress('work', id)
export const useAssetProgress = (id: number) => useProgress('asset', id)

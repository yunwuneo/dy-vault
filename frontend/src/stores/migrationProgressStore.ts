import { useCallback, useSyncExternalStore } from 'react'
import type { StorageMigrationView, StorageProgressEvent } from '../api/types'

export interface StorageMigrationProgress extends StorageProgressEvent {
  sampleAt: number
  bytesPerSec: number | null
}

type Sample = { at: number; bytes: number }
type Entry = { progress: StorageMigrationProgress; samples: Sample[]; expiry: ReturnType<typeof setTimeout> }
const entries = new Map<number, Entry>()
const pendingCancellations = new Set<string>()
let acceptedCancellation: string | undefined
const subscribers = new EventTarget()
const windowMs = 15_000
const warmupMs = 10_000

function notify(id: number) {
  subscribers.dispatchEvent(new Event(String(id)))
}

export function setStorageMigrationProgress(event: StorageProgressEvent) {
  const { id } = event
  const sampleAt = performance.now()
  const bytes = event.bytes_copied + event.bytes_skipped
  const previous = entries.get(id)
  if (previous) clearTimeout(previous.expiry)
  const samples = previous?.samples ?? []
  const last = samples.at(-1)
  if (last && (last.bytes > bytes || sampleAt - last.at >= windowMs)) samples.length = 0
  const cutoff = sampleAt - windowMs
  while (samples[1] && samples[1].at <= cutoff) samples.shift()
  const sample = { at: sampleAt, bytes }
  samples.push(sample)

  const first = samples[0] ?? sample
  const baselineAt = Math.max(cutoff, first.at)
  const elapsed = sampleAt - baselineAt
  const next = samples[1]
  const baselineBytes = next && baselineAt > first.at
    ? first.bytes + (next.bytes - first.bytes) * (baselineAt - first.at) / (next.at - first.at)
    : first.bytes
  const bytesPerSec = elapsed >= warmupMs ? (bytes - baselineBytes) / (elapsed / 1000) : null
  const entry: Entry = {
    progress: { ...event, sampleAt, bytesPerSec },
    samples,
    expiry: setTimeout(() => {
      if (entry.progress.bytesPerSec === null) return
      entry.progress = { ...entry.progress, bytesPerSec: null }
      notify(id)
    }, windowMs),
  }
  entries.set(id, entry)
  notify(id)
}

export function clearStorageMigrationProgress(id?: number) {
  const ids = id === undefined ? Array.from(entries.keys()) : [id]
  for (const migrationId of ids) {
    const entry = entries.get(migrationId)
    if (!entry) continue
    clearTimeout(entry.expiry)
    entries.delete(migrationId)
    notify(migrationId)
  }
}

function cancellationAttempt(migration: StorageMigrationView) {
  if (migration.cleanup_status === 'running') return `${migration.id}:cleanup:${migration.cleanup_started_at}`
  if (migration.status === 'running') return `${migration.id}:migrate:${migration.started_at}`
}

export function setStorageCancellationPending(migration: StorageMigrationView, pending: boolean) {
  const attempt = cancellationAttempt(migration)
  if (!attempt) return
  if (pending) pendingCancellations.add(attempt)
  else pendingCancellations.delete(attempt)
  notify(migration.id)
}

export function rememberStorageCancellation(migration: StorageMigrationView) {
  if (!migration.cancel_requested) return
  const attempt = cancellationAttempt(migration)
  if (!attempt || attempt === acceptedCancellation) return
  acceptedCancellation = attempt
  notify(migration.id)
}

function useMigrationSubscribe(id?: number | null) {
  return useCallback((callback: () => void) => {
    if (id == null) return () => {}
    const key = String(id)
    subscribers.addEventListener(key, callback)
    return () => subscribers.removeEventListener(key, callback)
  }, [id])
}

export function useStorageMigrationProgress(id?: number | null) {
  return useSyncExternalStore(useMigrationSubscribe(id), () => id == null ? undefined : entries.get(id)?.progress)
}

export function useStorageCancellationRequested(migration?: StorageMigrationView | null) {
  const id = migration?.id
  return useSyncExternalStore(useMigrationSubscribe(id), () => {
    if (!migration) return false
    const attempt = cancellationAttempt(migration)
    return Boolean(attempt && (migration.cancel_requested || pendingCancellations.has(attempt)
      || acceptedCancellation === attempt
      || (migration.status === 'running' && entries.get(migration.id)?.progress.cancel_requested)))
  })
}

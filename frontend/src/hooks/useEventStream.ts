import { useEffect, useEffectEvent, useState } from 'react'
import { expireSession } from '../api/client'
import type { StreamEvent } from '../api/types'
import { downloadProgressStore } from '../stores/downloadProgressStore'
import { clearStorageMigrationProgress, rememberStorageCancellation, setStorageMigrationProgress } from '../stores/migrationProgressStore'
import { emit, invalidate, invalidateSoon, invalidateStorage } from '../stores/updates'

type StreamStatus = 'connecting' | 'connected' | 'reconnecting' | 'fallback'

function parseFrame(frame: string) {
  let id = ''
  let name = ''
  const data = []
  for (const line of frame.split(/\r\n|\n|\r/)) {
    const colon = line.indexOf(':')
    if (colon <= 0) continue
    const value = line.slice(colon + 1).replace(/^ /, '')
    if (line.startsWith('id:')) id = value
    if (line.startsWith('event:')) name = value
    if (line.startsWith('data:')) data.push(value)
  }
  if (!name || !data.length) return
  try {
    const payload = JSON.parse(data.join('\n')) as unknown
    if (payload && typeof payload === 'object') {
      return { id, event: { name, data: payload } as StreamEvent }
    }
  } catch {
    // Ignore malformed frames and keep consuming subsequent events.
  }
}

function dispatch(event: StreamEvent) {
  switch (event.name) {
    case 'download.progress':
      downloadProgressStore.update(event.data)
      break
    case 'download.updated':
      emit(event.name, event.data)
      downloadProgressStore.remove(event.data.task_id)
      invalidateSoon('downloads')
      invalidateSoon('stats')
      invalidateSoon(`work:${event.data.work_id}`)
      break
    case 'job.updated':
      emit(event.name, event.data)
      invalidateSoon('jobs')
      invalidateSoon(`job:${event.data.id}`)
      if (event.data.status !== 'queued' && event.data.status !== 'running') {
        for (const topic of ['stats', 'accounts', 'collections', 'creators', 'library', 'downloads']) invalidateSoon(topic)
      }
      break
    case 'import.updated':
      emit(event.name, event.data)
      invalidateSoon('imports')
      invalidateSoon(`import:${event.data.id}`)
      if (['succeeded', 'partial_succeeded', 'canceled'].includes(event.data.status)
        && event.data.items_imported + event.data.items_merged > 0) {
        invalidateSoon('library')
        invalidateSoon('stats')
      }
      break
    case 'import.progress':
      emit(event.name, event.data)
      break
    case 'storage.migration.progress':
      setStorageMigrationProgress(event.data)
      break
    case 'storage.migration.updated': {
      const { id, status, cleanup_status } = event.data
      rememberStorageCancellation(event.data)
      if (status !== 'running' && status !== 'switching' && cleanup_status !== 'running') clearStorageMigrationProgress(id)
      emit(event.name, event.data)
      invalidateStorage()
      invalidateSoon(`storage-migration:${id}`)
      invalidateSoon('storage-migrations')
      break
    }
    case 'storage.location.updated':
      emit(event.name, event.data)
      invalidateStorage(true)
      break
    case 'work.archived':
      emit(event.name, event.data)
      invalidateSoon('stats')
      invalidateSoon('collections')
      invalidateSoon(`work:${event.data.work_id}`)
      break
    case 'work.interaction_updated':
      emit(event.name, event.data)
      invalidateSoon('stats')
      invalidateSoon('library')
      invalidateSoon(`work:${event.data.work_id}`)
      break
    case 'account.status_changed':
      emit(event.name, event.data)
      invalidate('accounts')
      invalidateSoon('downloads')
      break
    case 'creator.updated':
      emit(event.name, event.data)
      break
    case 'creator.merged':
      emit(event.name, event.data)
      break
    case 'account.deleted':
      emit(event.name, event.data)
      invalidate('accounts', 'stats', 'collections', 'creators', 'library', 'jobs', 'downloads', 'events', 'notifications')
      break
    case 'event.created':
      emit(event.name, event.data)
      invalidateSoon('events')
      if (event.data.level !== 'info') invalidateSoon('stats')
      if (event.data.category === 'availability') {
        invalidateSoon('library')
        if (event.data.work_id) invalidateSoon(`work:${event.data.work_id}`)
      }
      break
    case 'resync.required':
      downloadProgressStore.clear()
      clearStorageMigrationProgress()
      invalidateSoon('resync', 300)
      break
  }
}

export function useEventStream(enabled: boolean, onAuthExpired: () => void) {
  const [status, setStatus] = useState<StreamStatus>('connecting')
  const [attempt, setAttempt] = useState(0)
  const onExpired = useEffectEvent(onAuthExpired)
  useEffect(() => {
    if (!enabled) return
    const lifetime = new AbortController()
    let controller: AbortController
    let lastId = ''
    let failures = 0
    let retry: ReturnType<typeof setTimeout> | undefined
    let watchdog: ReturnType<typeof setTimeout> | undefined
    let warning: ReturnType<typeof setTimeout> | undefined
    let connectedBefore = false
    let offline = false
    let fallback = false
    const poll = setInterval(() => {
      if (offline && !document.hidden) invalidate('resync')
    }, 15_000)

    function lostConnection() {
      offline = true
      downloadProgressStore.clear()
      clearStorageMigrationProgress()
      warning ??= setTimeout(() => {
        if (!fallback) setStatus('reconnecting')
      }, 5000)
    }

    async function connect() {
      controller = new AbortController()
      const signal = controller.signal
      const jitter = () => 0.8 + Math.random() * 0.4
      let delay: number | undefined
      function touch() {
        clearTimeout(watchdog)
        watchdog = setTimeout(() => controller.abort(), 55_000)
      }
      try {
        touch()
        const response = await fetch('/api/v1/events/stream', {
          credentials: 'same-origin', cache: 'no-store', signal,
          headers: { Accept: 'text/event-stream', ...(lastId ? { 'Last-Event-ID': lastId } : {}) },
        })
        if (response.status === 401) {
          expireSession()
          onExpired()
          return
        }
        if (response.status === 503) {
          fallback = true
          setStatus('fallback')
          delay = 15_000 + Math.random() * 15_000
        } else if (response.ok && response.body && response.headers.get('Content-Type')?.includes('text/event-stream')) {
          clearTimeout(warning)
          warning = undefined
          if (offline || attempt > 0 || !connectedBefore) invalidateSoon('resync', 300)
          connectedBefore = true
          offline = false
          fallback = false
          failures = 0
          setStatus('connected')
          const reader = response.body.getReader()
          const decoder = new TextDecoder()
          let buffer = ''
          try {
            touch()
            while (!signal.aborted) {
              const { done, value } = await reader.read()
              if (done) break
              touch()
              buffer += decoder.decode(value, { stream: true })
              let boundary = /\r\n\r\n|\n\n|\r\r/.exec(buffer)
              while (boundary) {
                const frame = parseFrame(buffer.slice(0, boundary.index))
                buffer = buffer.slice(boundary.index + boundary[0].length)
                if (frame && (!frame.id || frame.id !== lastId)) {
                  if (frame.id) lastId = frame.id
                  dispatch(frame.event)
                }
                boundary = /\r\n\r\n|\n\n|\r\r/.exec(buffer)
              }
            }
          } finally {
            reader.releaseLock()
          }
        }
      } catch {
        // A network error or the heartbeat deadline leads to a delayed reconnect.
      } finally {
        clearTimeout(watchdog)
        controller.abort()
      }
      if (lifetime.signal.aborted) return
      if (delay === undefined && fallback) {
        fallback = false
        setStatus('reconnecting')
      }
      lostConnection()
      retry = setTimeout(() => { void connect() }, delay ?? Math.min(30_000, 1000 * 2 ** Math.min(failures++, 5) * jitter()))
    }

    void connect()
    return () => {
      lifetime.abort()
      controller.abort()
      clearInterval(poll)
      clearTimeout(retry)
      clearTimeout(watchdog)
      clearTimeout(warning)
      downloadProgressStore.clear()
      clearStorageMigrationProgress()
    }
  }, [enabled, attempt])
  return { status, reconnect: () => setAttempt((value) => value + 1) }
}

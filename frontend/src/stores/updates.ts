import type { StreamEvents } from '../api/types'

export const updates = new EventTarget()
const timers = new Map<string, ReturnType<typeof setTimeout>>()

export function invalidate(...topics: string[]) {
  for (const topic of topics) updates.dispatchEvent(new Event(topic))
}

export function invalidateSoon(topic: string, delay = 400) {
  // Coalesce bursts without postponing refresh indefinitely during active sync.
  if (timers.has(topic)) return
  timers.set(topic, setTimeout(() => {
    timers.delete(topic)
    invalidate(topic)
  }, delay))
}

export function invalidateStorage(locationChanged = false) {
  for (const topic of ['storage', 'stats', 'dashboard']) invalidateSoon(topic)
  if (locationChanged) {
    invalidateSoon('works')
    invalidateSoon('library')
  }
}

export function emit<K extends keyof StreamEvents>(name: K, detail: StreamEvents[K]) {
  updates.dispatchEvent(new CustomEvent(name, { detail }))
}

export function onStream<K extends keyof StreamEvents>(name: K, listener: (data: StreamEvents[K]) => void) {
  const callback = (event: Event) => listener((event as CustomEvent<StreamEvents[K]>).detail)
  updates.addEventListener(name, callback)
  return () => updates.removeEventListener(name, callback)
}

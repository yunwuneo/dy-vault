import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import { updates } from '../stores/updates'

export function useResource<T>(key: string | null, loader: (signal: AbortSignal) => Promise<T>, topic?: string, enabled = true) {
  const load = useEffectEvent(loader)
  const [result, setResult] = useState<{ key: string; data?: T; error?: unknown }>()
  const [revision, setRevision] = useState(0)
  const reload = useCallback(() => setRevision((value) => value + 1), [])
  useEffect(() => {
    if (key === null || !enabled) return
    const controller = new AbortController()
    load(controller.signal).then((data) => {
      if (!controller.signal.aborted) setResult({ key, data })
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setResult((previous) => ({ key, data: previous?.key === key ? previous.data : undefined, error }))
      }
    })
    return () => controller.abort()
  }, [key, revision, enabled])
  useEffect(() => {
    if (key === null || !topic) return
    updates.addEventListener(topic, reload)
    updates.addEventListener('resync', reload)
    return () => {
      updates.removeEventListener(topic, reload)
      updates.removeEventListener('resync', reload)
    }
  }, [key, topic, reload])
  const mutate = useCallback((update: (data: T) => T) => {
    setResult((previous) => previous && previous.key === key && previous.data !== undefined
      ? { ...previous, data: update(previous.data) } : previous)
  }, [key])
  const current = result?.key === key ? result : undefined
  return { data: current?.data, error: current?.error, loading: enabled && key !== null && !current, reload, mutate }
}

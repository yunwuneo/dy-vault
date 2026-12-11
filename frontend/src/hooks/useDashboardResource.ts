import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { DashboardResponse } from '../api/types'
import { updates } from '../stores/updates'

const topics = ['dashboard', 'stats', 'jobs', 'accounts', 'downloads', 'resync']
const refreshDelay = 1500

export function useDashboardResource(accountId: number | null, days: number, enabled = true) {
  const [result, setResult] = useState<{ accountId: number | null; days: number; data?: DashboardResponse; error?: unknown }>()
  const refresh = useRef<() => void>(undefined)
  const reload = useCallback(() => refresh.current?.(), [])

  useEffect(() => {
    if (!enabled) return
    let flight: AbortController | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    let dirty = true

    async function load() {
      if (document.hidden || flight || !dirty) return
      clearTimeout(timer)
      timer = undefined
      dirty = false
      const controller = new AbortController()
      flight = controller
      try {
        const data = await api.dashboard({ account_id: accountId, days, tz_offset_minutes: -new Date().getTimezoneOffset() }, controller.signal)
        if (!controller.signal.aborted) setResult({ accountId, days, data })
      } catch (error) {
        if (!controller.signal.aborted) setResult((previous) => ({ accountId, days, error,
          data: previous?.accountId === accountId ? previous.data : undefined,
        }))
      } finally {
        flight = undefined
        if (!controller.signal.aborted) schedule()
      }
    }

    function schedule() {
      if (!dirty || flight || timer !== undefined || document.hidden) return
      timer = setTimeout(() => {
        timer = undefined
        void load()
      }, refreshDelay)
    }

    function invalidate() {
      dirty = true
      schedule()
    }

    function onVisibility() {
      if (document.hidden) {
        clearTimeout(timer)
        timer = undefined
      } else if (dirty) void load()
    }

    refresh.current = () => {
      dirty = true
      void load()
    }
    for (const topic of topics) updates.addEventListener(topic, invalidate)
    document.addEventListener('visibilitychange', onVisibility)
    void load()
    return () => {
      flight?.abort()
      clearTimeout(timer)
      refresh.current = undefined
      for (const topic of topics) updates.removeEventListener(topic, invalidate)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [accountId, days, enabled])

  const scoped = enabled && result?.accountId === accountId ? result : undefined
  const current = scoped?.days === days ? scoped : undefined
  return { data: scoped?.data, error: current?.error, loading: enabled && !current, reload }
}

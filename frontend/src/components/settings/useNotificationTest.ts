import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../../api/client'
import { notifications } from '../../api/notifications'
import { invalidate } from '../../stores/updates'
import { notificationErrorText } from '../../utils/labels'

export function useNotificationTest(id?: number) {
  const request = useRef<AbortController | null>(null)
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; message: string; code?: string }>()
  useEffect(() => () => request.current?.abort(), [])

  async function run() {
    if (id === undefined || request.current) return
    const controller = new AbortController()
    request.current = controller
    const start = performance.now()
    setResult(undefined)
    setPending(true)
    try {
      const result = await notifications.test(id, controller.signal)
      if (!controller.signal.aborted) {
        const code = result.error_code ?? undefined
        setResult({ ok: result.ok, code, message: result.ok ? `测试推送成功 · ${Math.round(performance.now() - start)} ms`
          : [notificationErrorText(code, result.message), code].filter(Boolean).join(' · ') })
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        const code = error instanceof ApiError ? error.code : undefined
        const message = notificationErrorText(code, error instanceof ApiError ? error.message : '无法完成测试，请稍后重试。')
        setResult({ ok: false, code, message })
      }
    } finally {
      if (!controller.signal.aborted) {
        setPending(false)
        invalidate('notifications')
      }
      request.current = null
    }
  }

  return { run, pending, result, abort: () => request.current?.abort() }
}

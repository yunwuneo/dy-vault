import { useEffect, useState } from 'react'

export function useCountdown(until: number, precise = false) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!until) return
    let timer: ReturnType<typeof setTimeout>
    function tick() {
      clearTimeout(timer)
      const time = Date.now()
      setNow(time)
      const remaining = until - time
      if (remaining > 0) {
        const delay = !precise && remaining > 60_000 ? Math.min(15_000, remaining - 60_000) : Math.min(1000, remaining)
        timer = setTimeout(tick, delay)
      }
    }
    timer = setTimeout(tick, 0)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [until, precise])
  return until ? Math.max(0, Math.ceil((until - now) / 1000)) : 0
}

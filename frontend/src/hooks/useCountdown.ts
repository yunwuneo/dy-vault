import { useEffect, useState } from 'react'

export function useCountdown(until: number) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (!until) return
    const tick = () => setNow(Date.now())
    const timer = setInterval(tick, 200)
    tick()
    return () => clearInterval(timer)
  }, [until])
  return Math.max(0, Math.ceil((until - now) / 1000))
}

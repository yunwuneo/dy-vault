import { useRef, useState } from 'react'

export function useAction() {
  const running = useRef(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>()
  async function run(action: () => Promise<void>) {
    if (running.current) return
    running.current = true
    setError(undefined)
    setPending(true)
    try {
      await action()
    } catch (error) {
      setError(error)
    } finally {
      running.current = false
      setPending(false)
    }
  }
  return { run, pending, error, setError }
}

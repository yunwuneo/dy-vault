import { useEffect, useState } from 'react'

type Health = {
  status: 'ok'
  version: string
  auth_mode: 'local' | 'password'
}

type Connection =
  | { state: 'checking' }
  | { state: 'online'; health: Health }
  | { state: 'offline' }

const connectionLabel = {
  checking: '正在连接',
  online: '已连接',
  offline: '连接失败',
}

const connectionColor = {
  checking: 'bg-amber-500',
  online: 'bg-emerald-500',
  offline: 'bg-rose-500',
}

function isHealth(value: unknown): value is Health {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  return 'status' in value && value.status === 'ok'
    && 'version' in value && typeof value.version === 'string'
    && 'auth_mode' in value && (value.auth_mode === 'local' || value.auth_mode === 'password')
}

export function App() {
  const [connection, setConnection] = useState<Connection>({ state: 'checking' })

  useEffect(() => {
    const lifetime = new AbortController()
    let nextCheck: ReturnType<typeof setTimeout>

    async function checkHealth() {
      try {
        const response = await fetch('/api/v1/system/health', {
          cache: 'no-store',
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(5000)]),
        })
        const health: unknown = response.ok ? await response.json() : null
        if (!lifetime.signal.aborted) {
          setConnection(isHealth(health) ? { state: 'online', health } : { state: 'offline' })
        }
      } catch {
        if (!lifetime.signal.aborted) {
          setConnection({ state: 'offline' })
        }
      } finally {
        if (!lifetime.signal.aborted) {
          nextCheck = setTimeout(() => { void checkHealth() }, 15000)
        }
      }
    }

    void checkHealth()
    return () => {
      lifetime.abort()
      clearTimeout(nextCheck)
    }
  }, [])

  return (
    <main className="min-h-dvh bg-stone-50 px-6 py-20 text-stone-900 dark:bg-stone-950 dark:text-stone-100">
      <div className="mx-auto max-w-md">
        <h1 className="text-4xl font-semibold tracking-tight">dy-vault</h1>
        <div aria-live="polite" className="mt-6 border-t border-stone-200 pt-5 dark:border-stone-800">
          <p className="flex items-center gap-2.5 text-sm">
            <span aria-hidden="true" className={`size-2 rounded-full ${connectionColor[connection.state]}`} />
            {connectionLabel[connection.state]}
          </p>
          {connection.state === 'online' && (
            <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
              <dt className="text-stone-500 dark:text-stone-400">版本</dt>
              <dd className="font-mono">{connection.health.version}</dd>
              <dt className="text-stone-500 dark:text-stone-400">鉴权模式</dt>
              <dd className="font-mono">{connection.health.auth_mode}</dd>
            </dl>
          )}
        </div>
      </div>
    </main>
  )
}

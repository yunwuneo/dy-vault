import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { api, authExpired, setAuthMode } from './api/client'
import type { AuthView } from './api/types'
import { AppShell } from './components/Layout/AppShell'
import { ThemeProvider } from './components/Layout/Theme'
import { VaultProvider } from './components/Layout/VaultProvider'
import { Brand, ErrorNotice } from './components/ui'
import { WorkDetailPage } from './components/works/WorkDetail'
import { useResource } from './hooks/useResource'
import { AuthorProfilePage } from './pages/AuthorProfilePage'
import { CreatorsPage } from './pages/CreatorsPage'
import { CollectionsPage } from './pages/CollectionsPage'
import { FeedPage } from './pages/FeedPage'
import { LibraryPage } from './pages/LibraryPage'
import { LoginPage } from './pages/LoginPage'
import { SearchPage } from './pages/SearchPage'
import { safeRedirect } from './utils/safety'

const SettingsPage = lazy(() => import('./pages/SettingsPage').then(({ SettingsPage }) => ({ default: SettingsPage })))
const DashboardPage = lazy(() => import('./pages/DashboardPage').then(({ DashboardPage }) => ({ default: DashboardPage })))
const ImportPage = lazy(() => import('./pages/ImportPage').then(({ ImportPage }) => ({ default: ImportPage })))
const JobsPage = lazy(() => import('./pages/JobsPage').then(({ JobsPage }) => ({ default: JobsPage })))

function VaultRoutes() {
  const location = useLocation()
  const [session, setSession] = useState<AuthView>()
  const health = useResource('health', api.health)
  const auth = useResource('auth', async (signal) => {
    const result = await api.me(AbortSignal.any([signal, AbortSignal.timeout(5000)]))
    if (!signal.aborted) {
      setAuthMode(result.auth_mode)
      setSession(result)
    }
    return result
  }, 'resync')
  const expire = useCallback(() => {
    setSession((current) => current?.auth_mode === 'password' ? { ...current, authenticated: false } : current)
  }, [])
  useEffect(() => {
    authExpired.addEventListener('expired', expire)
    return () => authExpired.removeEventListener('expired', expire)
  }, [expire])

  if (!session) return <main className="boot-page">
    <Brand />
    {auth.loading ? <p role="status" className="muted">正在连接档案库…</p> : <ErrorNotice error={auth.error} retry={auth.reload} />}
  </main>
  if (session.auth_mode === 'password' && !session.authenticated) {
    if (location.pathname.toLowerCase().replace(/\/+$/, '') === '/login') {
      return <LoginPage version={health.data?.version} onLogin={setSession} />
    }
    const redirect = safeRedirect(location.pathname + location.search + location.hash)
    return <Navigate replace to={'/login?' + new URLSearchParams({ redirect })} />
  }

  return <Routes>
    <Route path="/login" element={<Navigate replace to={safeRedirect(new URLSearchParams(location.search).get('redirect'))} />} />
    <Route element={<VaultProvider auth={session} version={health.data?.version} onExpired={expire}><AppShell /></VaultProvider>}>
      <Route index element={<LibraryPage />} />
      <Route path="feed" element={<FeedPage />} />
      <Route path="search" element={<SearchPage />} />
      <Route path="authors/:secUid" element={<AuthorProfilePage />} />
      <Route path="dashboard" element={<Suspense fallback={<p className="page muted" role="status">正在加载概览…</p>}>
        <DashboardPage />
      </Suspense>} />
      <Route path="collections" element={<CollectionsPage />} />
      <Route path="collections/:collectionId" element={<LibraryPage />} />
      <Route path="creators" element={<CreatorsPage />} />
      <Route path="creators/:creatorId" element={<LibraryPage />} />
      <Route path="works/:workId" element={<WorkDetailPage />} />
      <Route path="import" element={<Suspense fallback={<p className="page muted" role="status">正在加载本地导入…</p>}>
        <ImportPage />
      </Suspense>} />
      <Route path="jobs" element={<Suspense fallback={<p className="page muted" role="status">正在加载任务…</p>}>
        <JobsPage />
      </Suspense>} />
      <Route path="settings" element={<Suspense fallback={<p className="page muted" role="status">正在加载设置…</p>}>
        <SettingsPage />
      </Suspense>} />
    </Route>
    <Route path="*" element={<Navigate replace to="/" />} />
  </Routes>
}

export function App() {
  return <ThemeProvider><VaultRoutes /></ThemeProvider>
}

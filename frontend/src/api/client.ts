import type {
  AccountPatch, AccountView, ApiKeyView, AuthorAggregate, AuthMode, AuthView, CollectionView, CredentialsInput,
  DownloadQuery, DownloadView, EventQuery, EventView, Health, IngestView, IssuedKey, JobInput, JobQuery, JobView,
  Json, Page, PageParams, RawVariant, RuntimeSettings, Stats, WorkDetail, WorksPage, WorksQuery,
} from './types'

const base = '/api/v1'
let authMode: AuthMode | undefined
export const authExpired = new EventTarget()

export function setAuthMode(mode: AuthMode) {
  authMode = mode
}

export function expireSession() {
  if (authMode === 'password') authExpired.dispatchEvent(new Event('expired'))
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string, readonly details: Json | undefined) {
    super(message)
    this.name = 'ApiError'
  }
}

type QueryValue = string | number | boolean | readonly string[] | undefined
function path(endpoint: string, values: object) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(values) as [string, QueryValue][]) {
    if (value === undefined) continue
    if (typeof value === 'object') {
      for (const item of value) query.append(key, item)
    } else {
      query.set(key, String(value))
    }
  }
  const suffix = query.toString()
  return suffix ? `${endpoint}?${suffix}` : endpoint
}

async function request<T>(endpoint: string, signal?: AbortSignal, method = 'GET', body?: object, raw = false): Promise<T> {
  const response = await fetch(base + endpoint, {
    method, signal, credentials: 'same-origin', cache: 'no-store',
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    if (response.status === 401 && endpoint !== '/auth/login' && endpoint !== '/auth/me') expireSession()
    const envelope = await response.json().catch(() => null) as {
      error?: { code?: string; message?: string; details?: Json }
    } | null
    throw new ApiError(response.status, envelope?.error?.code ?? 'HTTP_ERROR',
      envelope?.error?.message ?? `请求失败（HTTP ${response.status}）`, envelope?.error?.details)
  }
  return (response.status === 204 ? undefined : raw ? await response.text() : await response.json()) as T
}

export const api = {
  me: (signal?: AbortSignal) => request<AuthView>('/auth/me', signal),
  login: (password: string, signal?: AbortSignal) => request<AuthView>('/auth/login', signal, 'POST', { password }),
  logout: () => request<void>('/auth/logout', undefined, 'POST'),
  health: (signal?: AbortSignal) => request<Health>('/system/health', signal),
  stats: (signal?: AbortSignal) => request<Stats>('/system/stats', signal),
  accounts: (signal?: AbortSignal) => request<AccountView[]>('/accounts', signal),
  createAccount: () => request<AccountView>('/accounts', undefined, 'POST', { label: '主账号', adapter_name: 'f2' }),
  patchAccount: (id: number, data: AccountPatch) => request<AccountView>(`/accounts/${id}`, undefined, 'PATCH', data),
  credentials: (id: number, data: CredentialsInput, signal?: AbortSignal) => request<AccountView>(`/accounts/${id}/credentials`, signal, 'PUT', data),
  accountAction: (id: number, action: 'check-session' | 'pause' | 'resume') => request<AccountView>(`/accounts/${id}/${action}`, undefined, 'POST'),
  settings: (signal?: AbortSignal) => request<RuntimeSettings>('/settings', signal),
  patchSettings: (data: Partial<RuntimeSettings>) => request<RuntimeSettings>('/settings', undefined, 'PATCH', data),
  works: (params: WorksQuery, signal?: AbortSignal) => request<WorksPage>(path('/works', params), signal),
  work: (id: number, signal?: AbortSignal) => request<WorkDetail>(`/works/${id}`, signal),
  raw: (id: number, variant: RawVariant, signal?: AbortSignal) => request<string>(path(`/works/${id}/raw`, { variant }), signal, 'GET', undefined, true),
  authors: (params: PageParams & { q?: string }, signal?: AbortSignal) => request<Page<AuthorAggregate>>(path('/authors', params), signal),
  collections: (signal?: AbortSignal) => request<CollectionView[]>('/collections', signal),
  collection: (id: number, signal?: AbortSignal) => request<CollectionView>(`/collections/${id}`, signal),
  ingest: (account_id: number, input_text: string) => request<IngestView>('/works/ingest', undefined, 'POST', { account_id, input_text }),
  retryWork: (id: number, account_id?: number) => request<JobView>(`/works/${id}/retry`, undefined, 'POST', { account_id }),
  jobs: (params: JobQuery, signal?: AbortSignal) => request<Page<JobView>>(path('/jobs', params), signal),
  job: (id: number, signal?: AbortSignal) => request<JobView>(`/jobs/${id}`, signal),
  trigger: (data: JobInput) => request<JobView>('/jobs/trigger', undefined, 'POST', data),
  cancel: (id: number) => request<JobView>(`/jobs/${id}/cancel`, undefined, 'POST'),
  downloads: (params: DownloadQuery, signal?: AbortSignal) => request<Page<DownloadView>>(path('/downloads', params), signal),
  retryFailed: (account_id: number) => request<JobView>('/downloads/retry-failed', undefined, 'POST', { account_id }),
  events: (params: EventQuery, signal?: AbortSignal) => request<Page<EventView>>(path('/events', params), signal),
  ack: (id: number) => request<EventView>(`/events/${id}/ack`, undefined, 'POST'),
  ackAll: () => request<{ acknowledged_count: number }>('/events/ack-all', undefined, 'POST'),
  keys: (signal?: AbortSignal) => request<ApiKeyView[]>('/auth/api-keys', signal),
  createKey: (name: string, signal?: AbortSignal) => request<IssuedKey>('/auth/api-keys', signal, 'POST', { name }),
  revokeKey: (id: number) => request<void>(`/auth/api-keys/${id}`, undefined, 'DELETE'),
}

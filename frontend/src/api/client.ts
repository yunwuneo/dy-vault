import type {
  AccountCreate, AccountPatch, AccountView, ApiKeyView, AuthorAggregate, AuthMode, AuthView, CollectionView, CredentialsInput,
  CreatorBatchInput, CreatorBatchResult, CreatorBindInput, CreatorBindResult, CreatorCreateInput, CreatorCreateResult,
  CreatorMergeResult, CreatorPatch, CreatorQuery, CreatorSyncMode, CreatorView, FollowingView, ResolveCreatorInput, ResolveCreatorView,
  DashboardResponse, DownloadQuery, DownloadView, EventQuery, EventView, Health, IngestView, IssuedKey, JobInput, JobQuery, JobView,
  Json, Page, PageParams, RawVariant, RuntimeSettings, Stats, WorkDetail, WorkInteractionInput, WorkInteractionResult,
  WorkInteractionSyncInput, WorksPage, WorksQuery,
  StorageCleanupInput, StorageMigrationDetailView, StorageMigrationInput, StorageMigrationListResponse, StorageMountsResponse,
  StorageProbeView, StorageResetInput, StorageStatusView, StorageSwitchInput, StorageSwitchResponse,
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
export function path(endpoint: string, values: object) {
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

type ErrorEnvelope = { error?: { code?: string; message?: string; details?: Json } } | null

function responseError(endpoint: string, status: number, envelope: ErrorEnvelope) {
  if (status === 401 && endpoint !== '/auth/login' && endpoint !== '/auth/me') expireSession()
  return new ApiError(status, envelope?.error?.code ?? 'HTTP_ERROR',
    envelope?.error?.message ?? `请求失败（HTTP ${status}）`, envelope?.error?.details)
}

export async function request<T>(endpoint: string, signal?: AbortSignal, method = 'GET', body?: object | string, raw = false): Promise<T> {
  const response = await fetch(base + endpoint, {
    method, signal, credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-DyVault-Capabilities': 'creators', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    ...(body === undefined ? {} : {
      body: typeof body === 'string' ? body : JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const envelope = await response.json().catch(() => null) as ErrorEnvelope
    throw responseError(endpoint, response.status, envelope)
  }
  return (response.status === 204 ? undefined : raw ? await response.text() : await response.json()) as T
}

export interface UploadOptions {
  signal?: AbortSignal
  onProgress?: (event: ProgressEvent) => void
}

export function uploadFormData<T>(endpoint: string, formData: FormData, { signal, onProgress }: UploadOptions = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(signal.reason)
      return
    }
    const xhr = new XMLHttpRequest()
    const abort = () => xhr.abort()
    xhr.open('POST', base + endpoint)
    xhr.setRequestHeader('X-DyVault-Capabilities', 'creators')
    xhr.withCredentials = false
    xhr.responseType = 'json'
    xhr.upload.onprogress = onProgress ?? null
    xhr.onloadend = () => signal?.removeEventListener('abort', abort)
    xhr.onabort = () => reject(signal?.reason ?? new DOMException('Upload aborted', 'AbortError'))
    xhr.onerror = () => reject(new ApiError(0, 'UPLOAD_NETWORK_ERROR', '上传连接中断，请重试。', undefined))
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        if (xhr.status !== 204 && xhr.response === null) {
          reject(new ApiError(xhr.status, 'HTTP_ERROR', '服务器返回了无法读取的上传结果。', undefined))
        } else resolve(xhr.status === 204 ? undefined as T : xhr.response as T)
      } else reject(responseError(endpoint, xhr.status, xhr.response as ErrorEnvelope))
    }
    signal?.addEventListener('abort', abort, { once: true })
    try {
      xhr.send(formData)
    } catch (error) {
      signal?.removeEventListener('abort', abort)
      reject(error)
    }
  })
}

export const api = {
  me: (signal?: AbortSignal) => request<AuthView>('/auth/me', signal),
  login: (password: string, signal?: AbortSignal) => request<AuthView>('/auth/login', signal, 'POST', { password }),
  logout: () => request<void>('/auth/logout', undefined, 'POST'),
  health: (signal?: AbortSignal) => request<Health>('/system/health', signal),
  stats: (account_id?: number, signal?: AbortSignal) => request<Stats>(path('/system/stats', { account_id }), signal),
  dashboard: ({ account_id, days = 14, tz_offset_minutes = -new Date().getTimezoneOffset() }: {
    account_id?: number | null; days?: number; tz_offset_minutes?: number
  }, signal?: AbortSignal) => request<DashboardResponse>(path('/system/dashboard', {
    account_id: account_id ?? undefined, days, tz_offset_minutes,
  }), signal),
  accounts: (signal?: AbortSignal) => request<AccountView[]>('/accounts?include_archived=true', signal),
  createAccount: (data: AccountCreate) => request<AccountView>('/accounts', undefined, 'POST', data),
  deleteAccount: (id: number) => request<void>(`/accounts/${id}`, undefined, 'DELETE'),
  patchAccount: (id: number, data: AccountPatch) => request<AccountView>(`/accounts/${id}`, undefined, 'PATCH', data),
  credentials: (id: number, data: CredentialsInput, signal?: AbortSignal) => request<AccountView>(`/accounts/${id}/credentials`, signal, 'PUT', data),
  accountAction: (id: number, action: 'check-session' | 'pause' | 'resume' | 'archive' | 'unarchive') => request<AccountView>(`/accounts/${id}/${action}`, undefined, 'POST'),
  settings: (signal?: AbortSignal) => request<RuntimeSettings>('/settings', signal),
  patchSettings: (data: Partial<RuntimeSettings>) => request<RuntimeSettings>('/settings', undefined, 'PATCH', data),
  storageStatus: (signal?: AbortSignal) => request<StorageStatusView>('/storage', signal),
  reloadStorage: (signal?: AbortSignal) => request<StorageStatusView>('/storage/reload', signal, 'POST'),
  storageMounts: (signal?: AbortSignal) => request<StorageMountsResponse>('/storage/mounts', signal),
  probeStorage: (targetPath: string, signal?: AbortSignal) => request<StorageProbeView>('/storage/probe', signal, 'POST', { path: targetPath }),
  startStorageMigration: (input: StorageMigrationInput) => request<StorageMigrationDetailView>('/storage/migrations', undefined, 'POST', input),
  switchStorage: (input: StorageSwitchInput) => request<StorageSwitchResponse>('/storage/switch', undefined, 'POST', input),
  resetStorageToDefault: (input: StorageResetInput) => request<StorageSwitchResponse>('/storage/reset-to-default', undefined, 'POST', input),
  storageMigrations: (page = 1, pageSize = 50, signal?: AbortSignal) =>
    request<StorageMigrationListResponse>(path('/storage/migrations', { page, page_size: pageSize }), signal),
  storageMigration: (id: number, signal?: AbortSignal) => request<StorageMigrationDetailView>(`/storage/migrations/${id}`, signal),
  cancelStorageMigration: (id: number) => request<StorageMigrationDetailView>(`/storage/migrations/${id}/cancel`, undefined, 'POST'),
  cleanupStorageSource: (id: number, confirmSourcePath: string) =>
    request<StorageMigrationDetailView>(`/storage/migrations/${id}/cleanup-source`, undefined, 'POST', {
      confirm_source_path: confirmSourcePath,
    } satisfies StorageCleanupInput),
  works: (params: WorksQuery, signal?: AbortSignal) => request<WorksPage>(path('/works', params), signal),
  work: (id: number, signal?: AbortSignal, account_id?: number) => request<WorkDetail>(path(`/works/${id}`, { account_id }), signal),
  setWorkInteraction: (id: number, data: WorkInteractionInput) =>
    request<WorkInteractionResult>(`/works/${id}/interaction`, undefined, 'PUT', data),
  syncWorkInteraction: (id: number, data?: WorkInteractionSyncInput) =>
    request<WorkInteractionResult>(`/works/${id}/interaction/sync`, undefined, 'POST', data ?? {}),
  raw: (id: number, variant: RawVariant, signal?: AbortSignal) => request<string>(path(`/works/${id}/raw`, { variant }), signal, 'GET', undefined, true),
  authors: (params: PageParams & { q?: string; account_id?: number; include_removed_relations?: boolean }, signal?: AbortSignal) => request<Page<AuthorAggregate>>(path('/authors', params), signal),
  collections: (account_id?: number, signal?: AbortSignal) => request<CollectionView[]>(path('/collections', { account_id }), signal),
  creators: (params: CreatorQuery, signal?: AbortSignal) => request<Page<CreatorView>>(path('/creators', params), signal),
  creator: (id: number, signal?: AbortSignal) => request<CreatorView>(`/creators/${id}`, signal),
  resolveCreator: (data: ResolveCreatorInput, signal?: AbortSignal) => request<ResolveCreatorView>('/creators/resolve', signal, 'POST', data),
  createCreator: (data: CreatorCreateInput) => request<CreatorCreateResult>('/creators', undefined, 'POST', data),
  batchCreateCreators: (data: CreatorBatchInput) => request<CreatorBatchResult>('/creators/batch', undefined, 'POST', data),
  patchCreator: (id: number, data: CreatorPatch) => request<CreatorView>(`/creators/${id}`, undefined, 'PATCH', data),
  unsubscribeCreator: (id: number) => request<CreatorView>(`/creators/${id}`, undefined, 'DELETE'),
  syncCreator: (id: number, mode: CreatorSyncMode = 'incremental') => request<JobView>(`/creators/${id}/sync`, undefined, 'POST', { mode }),
  bindCreator: (id: number, data: CreatorBindInput) => request<CreatorBindResult>(`/creators/${id}/bind`, undefined, 'POST', data),
  mergeCreator: (id: number, target_creator_id: number) => request<CreatorMergeResult>(`/creators/${id}/merge`, undefined, 'POST', { target_creator_id }),
  accountFollowing: (id: number, params: { cursor?: string; count?: number; source_type?: 1 | 3 | 4 } = {}, signal?: AbortSignal) =>
    request<FollowingView>(path(`/accounts/${id}/following`, params), signal),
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
  ackAll: (account_id?: number) => request<{ acknowledged_count: number }>('/events/ack-all', undefined, 'POST', { account_id }),
  keys: (signal?: AbortSignal) => request<ApiKeyView[]>('/auth/api-keys', signal),
  createKey: (name: string, signal?: AbortSignal) => request<IssuedKey>('/auth/api-keys', signal, 'POST', { name }),
  revokeKey: (id: number) => request<void>(`/auth/api-keys/${id}`, undefined, 'DELETE'),
}

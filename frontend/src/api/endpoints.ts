import { path, request, uploadFormData } from './client'
import type { UploadOptions } from './client'
import type {
  ImportBatchQuery, ImportBatchView, ImportBulkSelectInput, ImportBulkSelectResult, ImportConfig,
  ImportDirectoryListing, ImportItemPatch, ImportItemQuery, ImportItemView, ImportUploadResult, Page,
} from './types'

const imports = '/imports'
const upload = (id: number) => `${imports}/uploads/${id}`
const batch = (id: number) => `${imports}/batches/${id}`

export const getImportConfig = (signal?: AbortSignal) => request<ImportConfig>(`${imports}/config`, signal)
export const listImportDirectories = (subpath: string, signal?: AbortSignal) =>
  request<ImportDirectoryListing>(path(`${imports}/directories`, { subpath }), signal)
export const startDirectoryScan = (data: { subpath: string; recursive: boolean; note: string | null }) =>
  request<ImportBatchView>(`${imports}/scans`, undefined, 'POST', data)
export const createUploadBatch = (note: string | null) =>
  request<ImportBatchView>(`${imports}/uploads`, undefined, 'POST', { note })
export const uploadBatchFiles = (id: number, formData: FormData, options?: UploadOptions) =>
  uploadFormData<ImportUploadResult>(`${upload(id)}/files`, formData, options)
export const triggerUploadScan = (id: number) => request<ImportBatchView>(`${upload(id)}/scan`, undefined, 'POST')
export const listImportBatches = (query: ImportBatchQuery, signal?: AbortSignal) =>
  request<Page<ImportBatchView>>(path(`${imports}/batches`, query), signal)
export const getImportBatch = (id: number, signal?: AbortSignal) => request<ImportBatchView>(batch(id), signal)
export const listImportItems = (id: number, query: ImportItemQuery, signal?: AbortSignal) =>
  request<Page<ImportItemView>>(path(`${batch(id)}/items`, query), signal)
export const patchImportItem = (id: number, itemId: number, data: ImportItemPatch) =>
  request<ImportItemView>(`${batch(id)}/items/${itemId}`, undefined, 'PATCH', data)
export const bulkSelectImportItems = (id: number, data: ImportBulkSelectInput) =>
  request<ImportBulkSelectResult>(`${batch(id)}/items/bulk-select`, undefined, 'POST', data)
export const commitImportBatch = (id: number, attach_relation_on_duplicate: boolean) =>
  request<ImportBatchView>(`${batch(id)}/commit`, undefined, 'POST', { attach_relation_on_duplicate })
export const cancelImportBatch = (id: number) => request<ImportBatchView>(`${batch(id)}/cancel`, undefined, 'POST')
export const deleteImportBatch = (id: number) => request<void>(batch(id), undefined, 'DELETE')

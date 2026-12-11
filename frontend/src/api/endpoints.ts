import { path, request, uploadFormData } from './client'
import type { UploadOptions } from './client'
import type {
  ImportCommitInput, ImportCreatorConfigPatch, ImportCreatorGroup, ImportCreatorOptions, ImportCreatorRemap, ImportScanInput, ImportUploadInput, PageParams,
  ImportBatchQuery, ImportBatchView, ImportBulkSelectInput, ImportBulkSelectResult, ImportConfig,
  ImportDirectoryListing, ImportItemPatch, ImportItemQuery, ImportItemView, ImportUploadResult, Page,
} from './types'

const imports = '/imports'
const upload = (id: number) => `${imports}/uploads/${id}`
const batch = (id: number) => `${imports}/batches/${id}`

export const getImportConfig = (signal?: AbortSignal) => request<ImportConfig>(`${imports}/config`, signal)
export const listImportDirectories = (subpath: string, signal?: AbortSignal) =>
  request<ImportDirectoryListing>(path(`${imports}/directories`, { subpath }), signal)
export const startDirectoryScan = (data: ImportScanInput) =>
  request<ImportBatchView>(`${imports}/scans`, undefined, 'POST', data)
export const createUploadBatch = (data: ImportUploadInput) =>
  request<ImportBatchView>(`${imports}/uploads`, undefined, 'POST', data)
export const uploadBatchFiles = (id: number, formData: FormData, options?: UploadOptions) =>
  uploadFormData<ImportUploadResult>(`${upload(id)}/files`, formData, options)
export const triggerUploadScan = (id: number, data?: ImportCreatorOptions) => request<ImportBatchView>(`${upload(id)}/scan`, undefined, 'POST', data)
export const listImportBatches = (query: ImportBatchQuery, signal?: AbortSignal) =>
  request<Page<ImportBatchView>>(path(`${imports}/batches`, query), signal)
export const getImportBatch = (id: number, signal?: AbortSignal) => request<ImportBatchView>(batch(id), signal)
export const listImportItems = (id: number, query: ImportItemQuery, signal?: AbortSignal) =>
  request<Page<ImportItemView>>(path(`${batch(id)}/items`, query), signal)
export const patchImportItem = (id: number, itemId: number, data: ImportItemPatch) =>
  request<ImportItemView>(`${batch(id)}/items/${itemId}`, undefined, 'PATCH', data)
export const bulkSelectImportItems = (id: number, data: ImportBulkSelectInput) =>
  request<ImportBulkSelectResult>(`${batch(id)}/items/bulk-select`, undefined, 'POST', data)
export const commitImportBatch = (id: number, data: ImportCommitInput) =>
  request<ImportBatchView>(`${batch(id)}/commit`, undefined, 'POST', data)
export const listImportCreatorGroups = (id: number, query: PageParams, signal?: AbortSignal) =>
  request<Page<ImportCreatorGroup>>(path(`${batch(id)}/creator-groups`, query), signal)
export const updateImportCreatorConfig = (id: number, data: ImportCreatorConfigPatch) =>
  request<ImportBatchView>(`${batch(id)}/creator-config`, undefined, 'PATCH', data)
export const remapImportCreatorGroup = (id: number, data: ImportCreatorRemap) =>
  request<ImportBatchView>(`${batch(id)}/creator-groups/remap`, undefined, 'POST', data)
export const cancelImportBatch = (id: number) => request<ImportBatchView>(`${batch(id)}/cancel`, undefined, 'POST')
export const deleteImportBatch = (id: number) => request<void>(batch(id), undefined, 'DELETE')

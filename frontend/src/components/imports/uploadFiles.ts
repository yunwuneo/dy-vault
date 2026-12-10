import type { ImportConfig } from '../../api/types'

export interface UploadFile { file: File; path: string }

const ignoredNames = new Set(['.ds_store', 'thumbs.db', 'desktop.ini', '@eadir', '#recycle', '.git'])
const chunkTarget = 256 * 1024 ** 2
const pathEncoder = new TextEncoder()

export function uploadFile(file: File, path = file.webkitRelativePath || file.name): UploadFile {
  return { file, path: path.replaceAll('\\', '/').replace(/^\/+/, '') }
}

export function ignoredUploadFile(path: string) {
  return path.split('/').some((name) => ignoredNames.has(name.toLowerCase()) || name.startsWith('._'))
}

export function uploadIssue({ file, path }: UploadFile, config: ImportConfig) {
  const segments = path.split('/')
  if (Array.from(path).length > 1024 || segments.length > 16 || /[\p{Cc}\p{Cs}]/u.test(path)
    || segments.some((part) => !part || part === '.' || part === '..' || /^[a-z]:/i.test(part) || pathEncoder.encode(part).length > 255)) {
    return '路径不受支持'
  }
  const extension = path.slice(path.lastIndexOf('/') + 1).match(/\.[^.]+$/)?.[0]?.toLowerCase()
  if (!extension || !config.supported_extensions.includes(extension)) return '将忽略'
  if (file.size > config.max_upload_file_mb * 1024 ** 2) return '超出单文件上限'
  return null
}

async function readEntry(entry: FileSystemEntry): Promise<UploadFile[]> {
  if (entry.isDirectory && ignoredUploadFile(entry.fullPath)) return []
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject))
    return [uploadFile(file, entry.fullPath)]
  }
  if (!entry.isDirectory) return []
  const reader = (entry as FileSystemDirectoryEntry).createReader()
  const files: UploadFile[] = []
  let entries: FileSystemEntry[]
  do {
    entries = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject))
    for (const child of entries) files.push(...await readEntry(child))
  } while (entries.length)
  return files
}

export function uploadForm(files: UploadFile[]) {
  const form = new FormData()
  for (const { file, path } of files) {
    form.append('files', file, path.slice(path.lastIndexOf('/') + 1))
    // The server also accepts a JSON vector and detects one by its opening bracket.
    form.append('relative_paths', files.length === 1 && path.trimStart().startsWith('[') ? JSON.stringify([path]) : path)
    form.append('last_modified_ms', String(Math.max(0, file.lastModified)))
  }
  return form
}

export async function droppedFiles(transfer: DataTransfer): Promise<UploadFile[]> {
  const items = Array.from(transfer.items).filter((item) => item.kind === 'file')
  if (!items.length) return Array.from(transfer.files, (file) => uploadFile(file))
  // Get all entries before awaiting, while the drop event still grants access.
  const entries = items.map((item) => ({ entry: item.webkitGetAsEntry?.(), file: item.getAsFile() }))
  const files: UploadFile[] = []
  for (const { entry, file } of entries) {
    if (entry) files.push(...await readEntry(entry))
    else if (file) files.push(uploadFile(file))
  }
  return files
}

export function* uploadChunks(files: UploadFile[], maxFiles: number) {
  let chunk: UploadFile[] = []
  let bytes = 0
  for (const entry of files) {
    if (chunk.length && (chunk.length >= maxFiles || bytes + entry.file.size > chunkTarget)) {
      yield { files: chunk, bytes }
      chunk = []
      bytes = 0
    }
    chunk.push(entry)
    bytes += entry.file.size
  }
  if (chunk.length) yield { files: chunk, bytes }
}

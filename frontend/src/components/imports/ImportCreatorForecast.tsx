import type { UploadFile } from './uploadFiles'
import type { ImportDirectoryListing } from '../../api/types'

export function ImportDirectoryCreatorForecast({ listing, onSingle, disabled }: {
  listing: ImportDirectoryListing; onSingle: () => void; disabled: boolean
}) {
  const { entries: directories, subpath, direct_file_count: loose } = listing
  const needsReview = directories.length === 0 || loose > 0
  return <section className={`notice tone-${needsReview ? 'warn' : 'neutral'} stack tight`} aria-label="服务器目录博主预估">
    <strong>当前层级 · 预计按 {directories.length} 个一级子目录识别博主</strong>
    {directories.slice(0, 6).map((entry) => <span key={entry.subpath} className="break-text">{entry.name} · {entry.direct_file_count} 个直接文件 · 含 {entry.direct_subdir_count} 个子目录</span>)}
    {directories.length > 6 && <span>还有 {directories.length - 6} 个子目录</span>}
    {directories.length === 0 && <small>此层级没有子目录。</small>}
    {loose > 0 && <small>{loose} 个文件位于当前层级，预检时将尝试从元数据识别作者。</small>}
    {directories.length > 200 && <small className="text-warn">子目录超过 200 个，请检查当前层级是否符合预期。</small>}
    <small className="muted">{subpath ? `扫描 ${subpath}。` : '扫描根目录。'}预检会读取文件元数据，最终分组可能调整。</small>
    {needsReview && <button type="button" className="button small fit" disabled={disabled} onClick={onSingle}>改为整批归入单个博主</button>}
  </section>
}

export function ImportCreatorForecast({ files, onSingle, disabled }: { files: UploadFile[]; onSingle: () => void; disabled: boolean }) {
  if (!files.length) return null
  const paths = files.map(({ path }) => path.split('/'))
  const root = paths[0]?.[0]
  const plausibleDir = (part: string | undefined) => part && !/^(?:[0-9]{6,}|local_[0-9a-f]{16}|\d{4}(?:-\d\d){0,2})$/i.test(part)
  const children = new Set(paths.filter((parts) => parts.length > 2 && plausibleDir(parts[1])).map((parts) => parts[1]))
  const strip = paths.every((parts) => parts.length > 1 && parts[0] === root)
    && (children.size > 1 || (children.size === 1 && paths.some((parts) => parts.length === 2)))
  const groups = new Map<string, number>()
  let loose = 0
  for (const path of paths) {
    const parts = strip ? path.slice(1) : path
    const name = parts.length > 1 ? parts[0] : undefined
    if (name && plausibleDir(name)) groups.set(name, (groups.get(name) ?? 0) + 1)
    else loose += 1
  }
  const needsReview = groups.size === 0 || loose > 0
  return <section className={`notice tone-${needsReview ? 'warn' : 'neutral'} stack tight`} aria-label="按目录预估博主" aria-live="polite">
    <strong>目录预估 · {groups.size} 组{loose > 0 && ` · ${loose} 个文件待识别`}</strong>
    {[...groups].slice(0, 6).map(([name, count]) => <span className="break-text" key={name}>{name} · {count} 个文件</span>)}
    {groups.size > 6 && <span>还有 {groups.size - 6} 组</span>}
    <small className="muted">预检会读取作品元数据，最终分组可能调整。</small>
    {needsReview && <button type="button" className="button small fit" disabled={disabled} onClick={onSingle}>改为整批归入单个博主</button>}
  </section>
}

import { HardDrive } from 'lucide-react'
import { CopyButton } from './ui'

export function StoragePath({ path, external = false, compact = false, copy = false, wrap = false }: {
  path: string; external?: boolean; compact?: boolean; copy?: boolean; wrap?: boolean
}) {
  const lastTwo = wrap ? undefined : path.match(/[^/]+(?:\/+[^/]+)?\/*$/)
  const split = Math.max(0, (lastTwo?.index ?? 0) - 1)
  const display = <code className="storage-path" title={path} data-external={external || undefined} data-compact={compact || undefined}>
    {external && <HardDrive size={12} strokeWidth={1.65} aria-hidden="true" />}
    <span className="storage-path-parts">
      {split > 0 && <span className="storage-path-prefix">{path.slice(0, split)}</span>}
      <span className="storage-path-tail">{path.slice(split)}</span>
    </span>
  </code>
  return copy ? <span className="storage-path-with-copy">
    {display}<CopyButton value={path} label="复制存储路径" iconOnly />
  </span> : display
}

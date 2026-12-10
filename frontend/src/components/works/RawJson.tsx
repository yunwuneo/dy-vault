import { Download } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api, ApiError } from '../../api/client'
import type { Json, RawVariant, WorkDetail } from '../../api/types'
import { CopyButton, EmptyState, ErrorNotice } from '../ui'

const labels: Record<RawVariant, string> = { latest: '最新', initial: '首次', tombstone: '失效存根', import_source: '导入原文' }
const descriptions: Record<RawVariant, string> = {
  latest: '最近一次有效快照', initial: '首次快照只写入一次',
  tombstone: '独立保存的失效存根', import_source: '导入时保留的原始元数据',
}
const variants: RawVariant[] = ['latest', 'initial', 'tombstone', 'import_source']
const jsonLimit = 512 * 1024
const indentLimit = 100

function JsonNode({ name, value, depth, expanded }: { name?: string; value: Json; depth: number; expanded: boolean }) {
  const key = name !== undefined && <span className="json-key">{JSON.stringify(name)}: </span>
  if (value === null || typeof value !== 'object') {
    return <div>{key}<span className={`json-${value === null ? 'null' : typeof value}`}>{JSON.stringify(value)}</span></div>
  }
  if (depth >= indentLimit) return <div>{key}{JSON.stringify(value)}</div>
  const entries = Object.entries(value)
  const list = Array.isArray(value)
  function children(rows: [string, Json][]) {
    return rows.map(([childKey, child]) => <JsonNode key={childKey} name={list ? undefined : childKey}
      value={child} depth={depth + 1} expanded={expanded} />)
  }
  return <details open={expanded || depth < 2}>
    <summary>{key}{list ? `[ ${entries.length} 项 ]` : `{ ${entries.length} 个键 }`}</summary>
    <div className="json-children">
      {list && entries.length > 20
        ? Array.from({ length: Math.ceil(entries.length / 20) }, (_, index) => {
          const start = index * 20
          return <details key={start} open={expanded}><summary>{start}–{Math.min(start + 19, entries.length - 1)}</summary>
            <div className="json-children">{children(entries.slice(start, start + 20))}</div>
          </details>
        })
        : children(entries)}
    </div>
  </details>
}

function downloadRaw(text: string, awemeId: string, variant: RawVariant) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${awemeId}_raw_${variant}.json`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

type RawRequest = { variant: RawVariant }

export function RawJson({ work, active, request }: { work: WorkDetail; active: boolean; request?: RawRequest }) {
  const available = { latest: work.has_raw_latest, initial: work.has_raw_initial, tombstone: work.has_raw_tombstone, import_source: work.has_import_source }
  const [selection, setSelection] = useState<{ variant: RawVariant; request?: RawRequest }>()
  const [cache, setCache] = useState<Partial<Record<RawVariant, string>>>({})
  const [failure, setFailure] = useState<{ variant: RawVariant; error: unknown }>()
  const [retry, setRetry] = useState(0)
  const [plain, setPlain] = useState(false)
  const [expansion, setExpansion] = useState({ expanded: false, revision: 0 })
  const requested = selection && selection.request === request ? selection.variant : request?.variant
  const variant = requested && available[requested] ? requested : variants.find((item) => available[item])
  const source = variant ? cache[variant] : undefined
  const id = work.id
  useEffect(() => {
    if (!active || !variant || source !== undefined) return
    const controller = new AbortController()
    api.raw(id, variant, controller.signal).then((value) => {
      if (!controller.signal.aborted) setCache((previous) => ({ ...previous, [variant]: value }))
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setFailure({ variant, error })
    })
    return () => controller.abort()
  }, [active, variant, source, id, retry])
  const decoded = useMemo(() => {
    if (source === undefined) return undefined
    if (new TextEncoder().encode(source).byteLength > jsonLimit) return { large: true as const }
    try {
      const tree = JSON.parse(source) as Json
      return { large: false as const, tree }
    } catch {
      return { large: false as const }
    }
  }, [source])
  const error = failure?.variant === variant ? failure?.error : undefined
  const missing = error instanceof ApiError && error.status === 404
  return <div className="stack" hidden={!active}>
    <div className="segmented options" role="group" aria-label="原始 JSON 变体">
      {variants.filter((value) => value !== 'import_source' || work.has_import_source).map((value) => <button type="button" key={value} disabled={!available[value]} className={value === variant ? 'selected' : ''}
        aria-pressed={value === variant} title={available[value] ? descriptions[value] : '此快照暂无文件'}
        onClick={() => { setSelection({ variant: value, request }); setPlain(false) }}>{labels[value]}</button>)}
    </div>
    {!variant || missing ? <EmptyState title={variant ? `当前作品没有${labels[variant]} JSON` : '暂无原始 JSON 快照'} />
      : error && source === undefined ? <ErrorNotice error={error} retry={() => { setFailure(undefined); setRetry(retry + 1) }} />
        : source === undefined ? <p className="muted" role="status">正在读取 JSON…</p>
          : <>
            <div className="row wrap">
              {!decoded?.large && decoded?.tree !== undefined && <>
                <button type="button" className="button small" onClick={() => setPlain(!plain)}>{plain ? '树形视图' : '原文'}</button>
                {!plain && <button type="button" className="button small" onClick={() => setExpansion((value) => ({
                  expanded: !value.expanded, revision: value.revision + 1,
                }))}>{expansion.expanded ? '收起至 2 层' : '展开全部'}</button>}
              </>}
              <CopyButton value={source} label="复制 JSON" />
              <button type="button" className="button small" onClick={() => downloadRaw(source, work.aweme_id, variant)}>
                <Download size={14} />下载 JSON
              </button>
            </div>
            {decoded?.large && <p className="muted">文件超过 512 KiB，使用原文预览。</p>}
            {plain || decoded?.tree === undefined ? <pre className="json-view"><code>{source}</code></pre>
              : <div className="json-view mono"><JsonNode key={`${variant}:${expansion.revision}`} value={decoded.tree}
                depth={0} expanded={expansion.expanded} /></div>}
          </>}
  </div>
}

import { ChevronRight, Search, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { WorkSummary, WorkType } from '../api/types'
import { ImmersiveFeedOverlay } from '../components/feed/ImmersiveFeed'
import { useVault } from '../components/Layout/VaultProvider'
import { EmptyState, ErrorNotice, Pagination, SkeletonGrid } from '../components/ui'
import { WorkCard } from '../components/works/WorkCard'
import { WorkDetailModal } from '../components/works/WorkDetail'
import { useDebounce } from '../hooks/useDebounce'
import { useResource } from '../hooks/useResource'
import { formatNumber } from '../utils/format'
import { workLabels } from '../utils/labels'
import { enumParam, positiveId } from '../utils/safety'

const quickFilters: { id: string; label: string; type?: WorkType; lost?: boolean }[] = [
  { id: 'video', label: '视频', type: 'video' },
  { id: 'image_album', label: '图文', type: 'image_album' },
  { id: 'live_album', label: '实况', type: 'live_album' },
  { id: 'unavailable', label: '已失效', lost: true },
]

export function SearchPage() {
  const { collections, selectedAccountId } = useVault()
  const location = useLocation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const inputRef = useRef<HTMLInputElement>(null)

  const urlQ = params.get('q') ?? ''
  const [draft, setDraft] = useState(urlQ)
  const [prevUrlQ, setPrevUrlQ] = useState(urlQ)
  if (urlQ !== prevUrlQ) {
    setPrevUrlQ(urlQ)
    if (urlQ !== draft.trim()) {
      setDraft(urlQ)
    }
  }

  const debouncedQ = useDebounce(draft.trim(), 240)
  const workType = enumParam(params.get('work_type'), workLabels)
  const lost = params.get('availability') === 'unavailable'
  const page = positiveId(params.get('page')) ?? 1
  const workId = positiveId(params.get('work'))

  const hasQuery = Boolean(debouncedQ || workType || lost)

  const results = useResource(
    hasQuery ? JSON.stringify([debouncedQ, workType, lost, page, selectedAccountId]) : null,
    (signal) => api.works({
      q: debouncedQ || undefined,
      work_type: workType || undefined,
      availability: lost ? 'unavailable' : undefined,
      account_id: selectedAccountId,
      sort: 'first_seen_desc',
      page,
      page_size: 30,
    }, signal),
    'library'
  )

  const works = results.data?.items ?? []

  const updateParams = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params)
    next.delete('page')
    next.delete('work')
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    void setParams(next, { replace: true })
  }

  const searchForWork = (id: number) => {
    const next = new URLSearchParams(params)
    next.set('work', String(id))
    return next
  }

  const openWork = (work: WorkSummary) => {
    void setParams(searchForWork(work.id), { replace: false, state: { workOverlay: true }, preventScrollReset: true })
  }

  const closeWork = () => {
    if (location.state?.workOverlay) { void navigate(-1); return }
    const next = new URLSearchParams(params)
    next.delete('work')
    void setParams(next, { replace: true, preventScrollReset: true })
  }

  const clearAll = () => {
    setDraft('')
    const next = new URLSearchParams()
    if (selectedAccountId !== undefined) next.set('account_id', String(selectedAccountId))
    void setParams(next, { replace: true })
    inputRef.current?.focus()
  }

  const frequentCollections = (collections.data ?? []).slice(0, 8)

  return (
    <section className="search-page" aria-label="搜索">
      <div className="search-page-head">
        <form
          className="search-box"
          role="search"
          onSubmit={(e) => {
            e.preventDefault()
            updateParams({ q: draft.trim() || undefined })
          }}
        >
          <Search size={16} />
          <input
            ref={inputRef}
            type="search"
            autoFocus
            maxLength={256}
            value={draft}
            placeholder="搜索文案、作者、话题或编号…"
            aria-label="搜索作品"
            onChange={(e) => {
              const value = e.target.value
              setDraft(value)
              updateParams({ q: value.trim() || undefined })
            }}
          />
          {(draft || workType || lost) && (
            <button type="button" className="search-clear" aria-label="清空搜索" onClick={clearAll}>
              <X size={15} />
            </button>
          )}
        </form>
      </div>

      {/* Empty query: quick type pills + hairline collection list */}
      {!hasQuery ? (
        <div className="search-quick-section">
          <div>
            <h2 style={{ marginBottom: 10 }}>快捷筛选</h2>
            <div className="search-pills">
              {quickFilters.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="collection-pill"
                  onClick={() => updateParams({
                    work_type: item.type,
                    availability: item.lost ? 'unavailable' : undefined,
                  })}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          {frequentCollections.length > 0 && (
            <div>
              <h2 style={{ marginBottom: 6 }}>收藏夹</h2>
              <div className="search-collection-list">
                {frequentCollections.map((col) => (
                  <Link key={col.id} className="search-collection-row" to={`/collections/${col.id}`}>
                    <span className="truncate">{col.name}</span>
                    <span className="row" style={{ gap: 4 }}>
                      <small>{formatNumber(col.archived_works)}</small>
                      <ChevronRight size={15} color="var(--text-tertiary)" />
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="collection-strip" role="group" aria-label="类型筛选">
            {quickFilters.map((item) => {
              const active = item.lost ? lost : workType === item.type
              return (
                <button
                  key={item.id}
                  type="button"
                  className="collection-pill"
                  aria-pressed={active}
                  onClick={() => updateParams({
                    work_type: item.type ? (active ? undefined : item.type) : undefined,
                    availability: item.lost ? (active ? undefined : 'unavailable') : undefined,
                  })}
                >
                  {item.label}
                </button>
              )
            })}
          </div>

          <ErrorNotice error={results.error} retry={results.reload} />
          {results.loading && <SkeletonGrid />}
          {results.data && (works.length ? (
            <div className="work-grid">
              {works.map((work) => (
                <WorkCard
                  key={work.id}
                  work={work}
                  href={`?${searchForWork(work.id)}`}
                  overlay
                  onOpen={openWork}
                />
              ))}
            </div>
          ) : (
            <div style={{ padding: 16 }}>
              <EmptyState title="没有找到匹配作品" action={<button type="button" className="button" onClick={clearAll}>清空条件</button>}>
                尝试缩短关键词或切换类型筛选。
              </EmptyState>
            </div>
          ))}
          {results.data && results.data.total > 30 && (
            <div style={{ paddingInline: 14 }}>
              <Pagination
                page={page}
                pageSize={30}
                total={results.data.total}
                onPage={(nextPage) => {
                  const next = new URLSearchParams(params)
                  if (nextPage === 1) next.delete('page')
                  else next.set('page', String(nextPage))
                  void setParams(next)
                }}
              />
            </div>
          )}
        </>
      )}

      {workId && (works.some((w) => w.id === workId) ? (
        <ImmersiveFeedOverlay
          works={works}
          initialWorkId={workId}
          contextTitle={debouncedQ ? `搜索 · ${debouncedQ}` : undefined}
          onClose={closeWork}
          onActiveWorkChange={(work) => {
            if (work.id !== workId) {
              void setParams(searchForWork(work.id), { replace: true, state: location.state, preventScrollReset: true })
            }
          }}
        />
      ) : (
        <WorkDetailModal workId={workId} close={closeWork} />
      ))}
    </section>
  )
}

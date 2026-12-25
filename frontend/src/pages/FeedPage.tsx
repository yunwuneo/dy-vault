import { Film } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { WorkSummary } from '../api/types'
import { FeedTopBar } from '../components/feed/FeedHUD'
import type { FeedScopeTab } from '../components/feed/FeedHUD'
import { ImmersiveFeed } from '../components/feed/ImmersiveFeed'
import { useVault } from '../components/Layout/VaultProvider'
import { ErrorNotice } from '../components/ui'
import { updates } from '../stores/updates'
import { withAccountParam } from '../utils/accounts'

export function FeedPage() {
  const { selectedAccountId } = useVault()
  const [tab, setTab] = useState<FeedScopeTab>('all')
  const [reloadNonce, setReloadNonce] = useState(0)
  const [items, setItems] = useState<WorkSummary[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadMoreError, setLoadMoreError] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [prevAccountId, setPrevAccountId] = useState(selectedAccountId)

  const epochRef = useRef(0)
  const loadMoreAbortRef = useRef<AbortController | null>(null)

  // Immediately clear stale list/cursor/errors when switching accounts
  if (selectedAccountId !== prevAccountId) {
    setPrevAccountId(selectedAccountId)
    setLoading(true)
    setLoadingMore(false)
    setLoadMoreError(false)
    setError(null)
    setItems([])
    setCursor(null)
    setHasMore(false)
  }

  const resetAndBump = useCallback((nextTab: FeedScopeTab) => {
    epochRef.current += 1
    loadMoreAbortRef.current?.abort()
    loadMoreAbortRef.current = null
    setTab(nextTab)
    setLoading(true)
    setLoadingMore(false)
    setLoadMoreError(false)
    setError(null)
    setItems([])
    setCursor(null)
    setHasMore(false)
  }, [])

  const handleTabChange = (nextTab: FeedScopeTab) => {
    if (nextTab === tab) return
    resetAndBump(nextTab)
  }

  const handleRetry = () => {
    epochRef.current += 1
    loadMoreAbortRef.current?.abort()
    setLoading(true)
    setError(null)
    setReloadNonce((n) => n + 1)
  }

  // Initial page load with AbortController + epoch guard
  useEffect(() => {
    const epoch = ++epochRef.current
    loadMoreAbortRef.current?.abort()
    loadMoreAbortRef.current = null
    const controller = new AbortController()
    api.works({
      account_id: selectedAccountId,
      source: tab === 'all' ? undefined : tab,
      sort: 'first_seen_desc',
      page: 1,
      page_size: 18,
    }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted || epoch !== epochRef.current) return
        setError(null)
        setItems(res.items)
        setCursor(res.next_cursor)
        setHasMore(Boolean(res.next_cursor))
        setLoadingMore(false)
        setLoadMoreError(false)
        setLoading(false)
      })
      .catch((err) => {
        if (controller.signal.aborted || epoch !== epochRef.current) return
        setError(err)
        setLoading(false)
      })
    return () => controller.abort()
  }, [tab, selectedAccountId, reloadNonce])

  // Subscribe to library/resync invalidations so newly archived works appear when empty or refreshed
  useEffect(() => {
    const onInvalidate = () => {
      if (items.length === 0 && !loading) {
        setReloadNonce((n) => n + 1)
      }
    }
    updates.addEventListener('library', onInvalidate)
    updates.addEventListener('resync', onInvalidate)
    return () => {
      updates.removeEventListener('library', onInvalidate)
      updates.removeEventListener('resync', onInvalidate)
    }
  }, [items.length, loading])

  const loadMore = useCallback(async () => {
    if (loadingMore || !hasMore || !cursor) return
    const epoch = epochRef.current
    loadMoreAbortRef.current?.abort()
    const controller = new AbortController()
    loadMoreAbortRef.current = controller
    setLoadingMore(true)
    setLoadMoreError(false)
    try {
      const res = await api.works({
        account_id: selectedAccountId,
        source: tab === 'all' ? undefined : tab,
        sort: 'first_seen_desc',
        page_size: 18,
        cursor,
      }, controller.signal)
      if (controller.signal.aborted || epoch !== epochRef.current) return
      setItems((prev) => {
        const seen = new Set(prev.map((w) => w.id))
        const added = res.items.filter((w) => !seen.has(w.id))
        return added.length ? [...prev, ...added] : prev
      })
      setCursor(res.next_cursor)
      setHasMore(Boolean(res.next_cursor))
    } catch {
      if (!controller.signal.aborted && epoch === epochRef.current) {
        setLoadMoreError(true)
      }
    } finally {
      if (!controller.signal.aborted && epoch === epochRef.current) {
        setLoadingMore(false)
      }
    }
  }, [loadingMore, hasMore, cursor, selectedAccountId, tab])

  if (loading) {
    return (
      <section className="feed-root" aria-label="刷库">
        <FeedTopBar mode="root" activeTab={tab} onTabChange={handleTabChange} />
        <div className="feed-empty" role="status">
          <p>正在加载作品流…</p>
        </div>
      </section>
    )
  }

  if (error) {
    return (
      <section className="feed-root" aria-label="刷库">
        <FeedTopBar mode="root" activeTab={tab} onTabChange={handleTabChange} />
        <div className="feed-empty">
          <ErrorNotice error={error} retry={handleRetry} />
        </div>
      </section>
    )
  }

  if (!items.length) {
    return (
      <section className="feed-root" aria-label="刷库">
        <FeedTopBar mode="root" activeTab={tab} onTabChange={handleTabChange} />
        <div className="feed-empty">
          <Film size={32} color="#636368" />
          <h2>{tab === 'like' ? '还没有点赞归档' : tab === 'bookmark' ? '还没有收藏归档' : '档案库还是空的'}</h2>
          <p>同步或导入作品后即可在这里沉浸刷库。</p>
          <div className="row wrap" style={{ justifyContent: 'center' }}>
            <Link className="button cta" to={withAccountParam('/jobs', selectedAccountId)}>前往同步</Link>
            <Link className="button subtle" to="/import">本地导入</Link>
          </div>
        </div>
      </section>
    )
  }

  return (
    <ImmersiveFeed
      key={`${tab}:${selectedAccountId ?? 'all'}`}
      works={items}
      mode="root"
      activeTab={tab}
      onTabChange={handleTabChange}
      onLoadMore={() => void loadMore()}
      hasMore={hasMore}
      loadingMore={loadingMore}
      loadMoreError={loadMoreError}
      onRetryLoadMore={() => void loadMore()}
    />
  )
}

import { Film } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { WorkSummary } from '../api/types'
import { FeedTopBar } from '../components/feed/FeedHUD'
import type { FeedOrderMode, FeedScopeTab } from '../components/feed/FeedHUD'
import { ImmersiveFeed } from '../components/feed/ImmersiveFeed'
import { useVault } from '../components/Layout/VaultProvider'
import { ErrorNotice } from '../components/ui'
import { updates } from '../stores/updates'
import { withAccountParam } from '../utils/accounts'
import { readPreference, savePreference } from '../utils/safety'

const orderKey = 'dy_vault_feed_order'
const SEED_MAX = 2_147_483_647

function nextRandomSeed(prev?: number): number {
  const draw = () => {
    if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
      const buf = new Uint32Array(1)
      crypto.getRandomValues(buf)
      return (buf[0]! % SEED_MAX) + 1
    }
    return Math.floor(Math.random() * SEED_MAX) + 1
  }
  let candidate = draw()
  if (prev !== undefined && candidate === prev) {
    candidate = (candidate % SEED_MAX) + 1
  }
  return candidate
}

function readOrderMode(): FeedOrderMode {
  return readPreference(orderKey) === 'latest' ? 'latest' : 'random'
}

export function FeedPage() {
  const { selectedAccountId } = useVault()
  const [tab, setTab] = useState<FeedScopeTab>('all')
  const [orderMode, setOrderMode] = useState<FeedOrderMode>(() => readOrderMode())
  const [seed, setSeed] = useState<number>(() => nextRandomSeed())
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
  const activeSeedRef = useRef(seed)
  const activeWorkIdRef = useRef<number | null>(null)
  const avoidFirstIdRef = useRef<number | null>(null)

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

  const clearList = useCallback(() => {
    epochRef.current += 1
    loadMoreAbortRef.current?.abort()
    loadMoreAbortRef.current = null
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
    avoidFirstIdRef.current = null
    activeWorkIdRef.current = null
    clearList()
    setTab(nextTab)
  }

  const handleToggleOrderMode = useCallback(() => {
    avoidFirstIdRef.current = null
    activeWorkIdRef.current = null
    clearList()
    setOrderMode((prev) => {
      const next: FeedOrderMode = prev === 'random' ? 'latest' : 'random'
      savePreference(orderKey, next)
      if (next === 'random') {
        setSeed((current) => nextRandomSeed(current))
      }
      return next
    })
  }, [clearList])

  const handleReshuffle = useCallback(() => {
    avoidFirstIdRef.current = activeWorkIdRef.current
    activeWorkIdRef.current = null
    clearList()
    if (orderMode === 'random') {
      setSeed((current) => nextRandomSeed(current))
    } else {
      setReloadNonce((n) => n + 1)
    }
  }, [clearList, orderMode])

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
    const run = async () => {
      if (orderMode === 'random') {
        let usedSeed = seed
        let res = await api.works({
          account_id: selectedAccountId,
          source: tab === 'all' ? undefined : tab,
          sort: 'random',
          seed: usedSeed,
          page: 1,
          page_size: 18,
        }, controller.signal)
        if (controller.signal.aborted || epoch !== epochRef.current) return
        if (avoidFirstIdRef.current !== null && res.total > 1 && res.items[0]?.id === avoidFirstIdRef.current) {
          usedSeed = nextRandomSeed(seed)
          res = await api.works({
            account_id: selectedAccountId,
            source: tab === 'all' ? undefined : tab,
            sort: 'random',
            seed: usedSeed,
            page: 1,
            page_size: 18,
          }, controller.signal)
          if (controller.signal.aborted || epoch !== epochRef.current) return
        }
        avoidFirstIdRef.current = null
        activeSeedRef.current = usedSeed
        return res
      }
      avoidFirstIdRef.current = null
      return api.works({
        account_id: selectedAccountId,
        source: tab === 'all' ? undefined : tab,
        sort: 'first_seen_desc',
        page: 1,
        page_size: 18,
      }, controller.signal)
    }
    run()
      .then((res) => {
        if (!res || controller.signal.aborted || epoch !== epochRef.current) return
        activeWorkIdRef.current = res.items[0]?.id ?? null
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
  }, [tab, orderMode, seed, selectedAccountId, reloadNonce])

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

  // Reshuffle/refresh when clicking the active "首页" nav tab again
  useEffect(() => {
    const onReshuffleEvent = () => handleReshuffle()
    window.addEventListener('dy-vault:feed-reshuffle', onReshuffleEvent)
    return () => window.removeEventListener('dy-vault:feed-reshuffle', onReshuffleEvent)
  }, [handleReshuffle])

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
        sort: orderMode === 'random' ? 'random' : 'first_seen_desc',
        ...(orderMode === 'random' ? { seed: activeSeedRef.current } : {}),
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
  }, [loadingMore, hasMore, cursor, selectedAccountId, tab, orderMode])

  const topBarProps = {
    mode: 'root' as const,
    activeTab: tab,
    onTabChange: handleTabChange,
    orderMode,
    onToggleOrderMode: handleToggleOrderMode,
    onReshuffle: handleReshuffle,
  }

  if (loading) {
    return (
      <section className="feed-root" aria-label="首页">
        <FeedTopBar {...topBarProps} />
        <div className="feed-empty" role="status">
          <p>正在加载作品流…</p>
        </div>
      </section>
    )
  }

  if (error) {
    return (
      <section className="feed-root" aria-label="首页">
        <FeedTopBar {...topBarProps} />
        <div className="feed-empty">
          <ErrorNotice error={error} retry={handleRetry} />
        </div>
      </section>
    )
  }

  if (!items.length) {
    return (
      <section className="feed-root" aria-label="首页">
        <FeedTopBar {...topBarProps} />
        <div className="feed-empty">
          <Film size={32} color="#636368" />
          <h2>{tab === 'like' ? '还没有点赞归档' : tab === 'bookmark' ? '还没有收藏归档' : '档案库还是空的'}</h2>
          <p>同步或导入作品后即可在这里沉浸浏览。</p>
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
      key={`${tab}:${orderMode}:${seed}:${reloadNonce}:${selectedAccountId ?? 'all'}`}
      works={items}
      mode="root"
      activeTab={tab}
      onTabChange={handleTabChange}
      orderMode={orderMode}
      onToggleOrderMode={handleToggleOrderMode}
      onReshuffle={handleReshuffle}
      onActiveWorkChange={(work) => { activeWorkIdRef.current = work.id }}
      onLoadMore={() => void loadMore()}
      hasMore={hasMore}
      loadingMore={loadingMore}
      loadMoreError={loadMoreError}
      onRetryLoadMore={() => void loadMore()}
    />
  )
}

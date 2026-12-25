import { ChevronLeft, Ellipsis, UserPlus } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { TouchEvent as ReactTouchEvent } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type { WorkSummary } from '../api/types'
import { AccountSelect } from '../components/AccountSelect'
import { ImmersiveFeedOverlay } from '../components/feed/ImmersiveFeed'
import { useVault } from '../components/Layout/VaultProvider'
import { Avatar, CopyButton, Dialog, EmptyState, ErrorNotice, Pagination, SkeletonGrid } from '../components/ui'
import { WorkCard } from '../components/works/WorkCard'
import { WorkDetailModal } from '../components/works/WorkDetail'
import { useAction } from '../hooks/useAction'
import { useResource } from '../hooks/useResource'
import { formatCompact, formatNumber } from '../utils/format'
import { positiveId, trustedShareUrl } from '../utils/safety'
import { creatorError, creatorHref, refreshCreators } from '../components/creators/creatorStatus'

const RESERVED_SEC_UIDS = new Set(['self', 'detail', 'profile'])
function isValidSecUid(value: string) {
  return /^[A-Za-z0-9_-]{1,256}$/.test(value) && !RESERVED_SEC_UIDS.has(value.toLowerCase())
}

export function AuthorProfilePage() {
  const { secUid = '' } = useParams()
  const validSecUid = isValidSecUid(secUid)
  const location = useLocation()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const { activeAccounts, selectedAccountId, notify } = useVault()
  const action = useAction()
  const [showSig, setShowSig] = useState(false)
  const [sigOverflow, setSigOverflow] = useState(false)
  const [subscribeModal, setSubscribeModal] = useState(false)
  const [chosenAccountId, setChosenAccountId] = useState<number | undefined>()
  const sigRef = useRef<HTMLParagraphElement>(null)
  const menuRef = useRef<HTMLDetailsElement>(null)
  const swipeStartRef = useRef<{ x: number; y: number } | null>(null)
  const sigId = useId()

  const lost = params.get('availability') === 'unavailable'
  const page = positiveId(params.get('page')) ?? 1
  const workId = positiveId(params.get('work'))

  const authorRes = useResource(
    validSecUid ? `author:${secUid}:${selectedAccountId ?? 'all'}` : null,
    async (signal) => {
      const res = await api.authors({ q: secUid, account_id: selectedAccountId, page_size: 20 }, signal)
      return res.items.find((item) => item.sec_uid === secUid) ?? null
    }
  )

  const existingCreatorRes = useResource(
    validSecUid ? `author-creator:${secUid}:${selectedAccountId ?? 'all'}` : null,
    async (signal) => {
      const res = await api.creators({ q: secUid, account_id: selectedAccountId, include_unsubscribed: true, page_size: 20 }, signal)
      return res.items.find((item) => item.sec_uid === secUid && item.state !== 'merged') ?? null
    },
    'creators'
  )

  const worksRes = useResource(
    validSecUid ? `author-works:${secUid}:${selectedAccountId ?? 'all'}:${lost ? 'lost' : 'all'}:${page}` : null,
    (signal) => api.works({
      author_sec_uid: secUid,
      account_id: selectedAccountId,
      availability: lost ? 'unavailable' : undefined,
      sort: 'published_desc',
      page,
      page_size: 30,
    }, signal),
    'library'
  )

  const author = authorRes.data
  const existingCreator = existingCreatorRes.data
  const works = worksRes.data?.items ?? []
  const firstWork = works[0]
  const nickname = author?.nickname || existingCreator?.nickname || firstWork?.author_nickname || '未知作者'
  const uniqueId = author?.unique_id || existingCreator?.unique_id || firstWork?.author_unique_id
  const signature = author?.signature || existingCreator?.signature
  const avatarUrl = existingCreator?.avatar_url || firstWork?.author_avatar_url
  const archivedCount = author?.archived_works ?? worksRes.data?.total ?? 0
  const homeUrl = validSecUid ? trustedShareUrl(`https://www.douyin.com/user/${secUid}`) : null

  useEffect(() => {
    const el = sigRef.current
    if (!el || showSig) return
    const measure = () => setSigOverflow(el.scrollHeight > el.clientHeight + 2)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [signature, showSig])

  const defaultAccount = selectedAccountId !== undefined
    ? activeAccounts.find((a) => a.id === selectedAccountId)
    : activeAccounts.length === 1 ? activeAccounts[0] : undefined

  function executeSubscribe(accountId: number) {
    if (!validSecUid) return
    void action.run(async () => {
      try {
        const res = await api.createCreator({
          account_id: accountId,
          input_text: `https://www.douyin.com/user/${secUid}`,
          sync_enabled: true,
          sync_now: false,
        })
        refreshCreators()
        setSubscribeModal(false)
        notify(res.status === 'already_exists' ? '已在订阅列表中' : '已订阅该博主')
        void navigate(creatorHref(res.creator.id), { replace: true })
      } catch (err) {
        notify(creatorError(err), 'warn')
      }
    })
  }

  function handleSubscribeClick() {
    if (defaultAccount) {
      executeSubscribe(defaultAccount.id)
    } else if (activeAccounts.length > 1) {
      setChosenAccountId(activeAccounts[0]?.id)
      setSubscribeModal(true)
    } else {
      void navigate('/creators?add=link')
    }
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

  const toggleTab = (toLost: boolean) => {
    const next = new URLSearchParams(params)
    next.delete('page')
    next.delete('work')
    if (toLost) next.set('availability', 'unavailable')
    else next.delete('availability')
    void setParams(next, { replace: true, preventScrollReset: true })
  }

  function onGridTouchStart(event: ReactTouchEvent<HTMLDivElement>) {
    const touch = event.touches[0]
    if (!touch || touch.clientX < 24) return
    swipeStartRef.current = { x: touch.clientX, y: touch.clientY }
  }

  function onGridTouchEnd(event: ReactTouchEvent<HTMLDivElement>) {
    const start = swipeStartRef.current
    swipeStartRef.current = null
    if (!start) return
    const touch = event.changedTouches[0]
    if (!touch) return
    const dx = touch.clientX - start.x
    const dy = touch.clientY - start.y
    if (Math.abs(dx) < 64 || Math.abs(dy) > 48 || Math.abs(dx) < Math.abs(dy) * 1.5) return
    if (dx < 0 && !lost) toggleTab(true)
    else if (dx > 0 && lost) toggleTab(false)
  }

  if (!validSecUid) {
    return (
      <section className="page">
        <EmptyState title="作者标识无效" action={<Link className="button" to="/creators">返回博主列表</Link>} />
      </section>
    )
  }

  return (
    <section className="page library-page profile-mode" aria-label={nickname}>
      {/* Mobile-only minimal back top bar */}
      <div className="profile-topbar">
        <button type="button" className="button icon-button flat" aria-label="返回" onClick={() => void navigate(-1)}>
          <ChevronLeft size={22} />
        </button>
        <span className="profile-topbar-title">{nickname}</span>
        <span style={{ width: 34 }} aria-hidden="true" />
      </div>

      {/* 3-layer minimalist author profile header */}
      <header className="profile-header">
        <div className="profile-row-1">
          <Avatar url={avatarUrl} name={nickname} size={64} />
          <div className="profile-name-block">
            <h1>{nickname}</h1>
            <p className="profile-sub">
              {uniqueId ? `@${uniqueId}` : '未订阅作者'}
            </p>
          </div>
        </div>

        {signature && (
          <div>
            <p id={sigId} ref={sigRef} className={showSig ? 'profile-bio' : 'profile-bio clamped'}>
              {signature}
            </p>
            {(showSig || sigOverflow) && (
              <button
                type="button"
                className="text-button"
                style={{ fontSize: 12, marginTop: 2 }}
                aria-expanded={showSig}
                aria-controls={sigId}
                onClick={() => setShowSig(!showSig)}
              >
                {showSig ? '收起' : '展开'}
              </button>
            )}
          </div>
        )}

        <div className="profile-stats">
          <span className="profile-stat">
            <strong title={formatNumber(archivedCount)}>{formatCompact(archivedCount)}</strong>已归档
          </span>
        </div>

        <div className="profile-actions">
          {existingCreator ? (
            <Link className="button cta" to={creatorHref(existingCreator.id)}>
              {existingCreator.state === 'active' ? '已订阅 · 查看主页' : '查看博主档案'}
            </Link>
          ) : (
            <button type="button" className="button cta" disabled={action.pending} onClick={handleSubscribeClick}>
              <UserPlus size={15} />订阅博主
            </button>
          )}
          <details ref={menuRef} className="popover creator-menu">
            <summary className="button subtle icon-button" aria-label="更多操作">
              <Ellipsis size={18} />
            </summary>
            <div className="popover-panel stack tight">
              <CopyButton value={secUid} label="复制 sec_uid" />
              {homeUrl && (
                <a className="button flat small" href={homeUrl} target="_blank" rel="noopener noreferrer">
                  在抖音打开主页
                </a>
              )}
            </div>
          </details>
        </div>
      </header>

      <div className="profile-tabs-bar">
        <div className="profile-tabs-list" role="tablist" aria-label="作者作品分类">
          <button type="button" role="tab" className="profile-tab" aria-selected={!lost} onClick={() => toggleTab(false)}>
            作品
          </button>
          <button type="button" role="tab" className="profile-tab" aria-selected={lost} onClick={() => toggleTab(true)}>
            已失效
          </button>
        </div>
      </div>

      <div className="library-grid-start" onTouchStart={onGridTouchStart} onTouchEnd={onGridTouchEnd}>
        <ErrorNotice error={authorRes.error ?? worksRes.error} retry={() => { authorRes.reload(); worksRes.reload() }} />
        {worksRes.loading && <SkeletonGrid />}
        {worksRes.data && (works.length ? (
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
          <EmptyState title={lost ? '暂无已失效作品' : '暂无已归档作品'} />
        ))}
        {worksRes.data && worksRes.data.total > 30 && (
          <Pagination
            page={page}
            pageSize={30}
            total={worksRes.data.total}
            onPage={(nextPage) => {
              const next = new URLSearchParams(params)
              if (nextPage === 1) next.delete('page')
              else next.set('page', String(nextPage))
              void setParams(next)
            }}
          />
        )}
      </div>

      {subscribeModal && (
        <Dialog title="选择订阅归属账号" onClose={() => setSubscribeModal(false)} dismissible={!action.pending}>
          <div className="dialog-body stack">
            <p className="muted">当前处于全部账号视角，请选择要用于订阅该博主的抖音账号。</p>
            <AccountSelect
              accounts={activeAccounts}
              value={chosenAccountId}
              onChange={setChosenAccountId}
              label="订阅账号"
              disabled={action.pending}
            />
            <div className="actions">
              <button type="button" className="button" disabled={action.pending} onClick={() => setSubscribeModal(false)}>取消</button>
              <button
                type="button"
                className="button cta"
                disabled={action.pending || !chosenAccountId}
                onClick={() => { if (chosenAccountId) executeSubscribe(chosenAccountId) }}
              >
                确认订阅
              </button>
            </div>
          </div>
        </Dialog>
      )}

      {workId && (works.some((w) => w.id === workId) ? (
        <ImmersiveFeedOverlay
          works={works}
          initialWorkId={workId}
          contextTitle={nickname}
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

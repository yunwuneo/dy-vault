import { ChevronLeft, Ellipsis, Link2, PauseCircle, PlayCircle, RefreshCw } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { CreatorView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { formatCompact, formatNumber } from '../../utils/format'
import { trustedShareUrl } from '../../utils/safety'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { Avatar, CopyButton, Dialog, ErrorNotice } from '../ui'
import { creatorAccountIssue, creatorError, creatorImportHref, creatorUnavailable, refreshCreators } from './creatorStatus'

export function CreatorDetailHeader({ creator, heading, onBind, onUnavailable }: {
  creator: CreatorView; heading: string; onBind: () => void; onUnavailable: () => void
}) {
  const { accountMap, listJobForAccount, notify, updateJob, writePause } = useVault()
  const action = useAction()
  const [showSignature, setShowSignature] = useState(false)
  const [signatureOverflow, setSignatureOverflow] = useState(false)
  const [dialog, setDialog] = useState<'edit' | 'remove' | 'deep'>()
  const [name, setName] = useState(creator.nickname)
  const [note, setNote] = useState(creator.note ?? '')
  const signatureRef = useRef<HTMLParagraphElement>(null)
  const menuRef = useRef<HTMLDetailsElement>(null)
  const signatureId = useId()

  const local = creator.kind === 'local'
  const removed = creator.state === 'unsubscribed'
  const isUnavailable = creatorUnavailable(creator)
  const readOnly = Boolean(creator.account_archived_at) || creator.state === 'merged'
  const syncIssue = writePause?.message ?? (creatorAccountIssue(accountMap.get(creator.account_id)) ||
    (listJobForAccount(creator.account_id) ? '已有列表同步任务' : undefined))
  const home = creator.sec_uid ? trustedShareUrl(`https://www.douyin.com/user/${encodeURIComponent(creator.sec_uid)}`) : null

  useEffect(() => {
    const element = signatureRef.current
    if (!element || showSignature) return
    const measure = () => setSignatureOverflow(element.scrollHeight > element.clientHeight + 2)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [creator.signature, showSignature])

  function closeMenu() {
    if (menuRef.current) menuRef.current.open = false
  }

  function patch(data: Parameters<typeof api.patchCreator>[1], message: string) {
    void action.run(async () => {
      try {
        await api.patchCreator(creator.id, data)
        refreshCreators()
        setDialog(undefined)
        notify(message)
      } catch (error) {
        if (dialog) throw error
        notify(creatorError(error), 'warn')
      }
    })
  }

  function sync(mode: 'incremental' | 'deep') {
    if (syncIssue) return
    closeMenu()
    void action.run(async () => {
      try {
        const job = await api.syncCreator(creator.id, mode)
        updateJob(job)
        notify(`同步任务 #${job.id} 已入队`)
      } catch (error) { notify(creatorError(error), 'warn') }
      refreshAfterJob()
    })
  }

  const removeLabel = local ? '归档本地博主' : '移出订阅'

  return (
    <>
      {/* Mobile-only minimal back top bar */}
      <div className="profile-topbar">
        <Link to="/creators" className="button icon-button flat" aria-label="返回博主列表">
          <ChevronLeft size={22} />
        </Link>
        <span className="profile-topbar-title">{creator.nickname}</span>
        <span style={{ width: 34 }} aria-hidden="true" />
      </div>

      {/* Strictly 3-layer minimalist creator header */}
      <header className="profile-header">
        {/* Layer 1: Avatar + nickname / handle */}
        <div className="profile-row-1">
          <Avatar url={creator.avatar_url} name={creator.nickname} size={64} />
          <div className="profile-name-block">
            <h1 id={heading} title={creator.nickname}>{creator.nickname}</h1>
            <p className="profile-sub">
              {creator.unique_id ? `@${creator.unique_id}` : local ? '本地导入博主' : '抖音号未公开'}
              {removed && ' · 已移出'}
              {!removed && !local && !creator.sync_enabled && ' · 已暂停'}
            </p>
          </div>
        </div>

        {/* Layer 2: Max 2-line expandable signature */}
        {creator.signature && (
          <div>
            <p
              id={signatureId}
              ref={signatureRef}
              className={showSignature ? 'profile-bio' : 'profile-bio clamped'}
            >
              {creator.signature}
            </p>
            {(showSignature || signatureOverflow) && (
              <button
                type="button"
                className="text-button"
                style={{ fontSize: 12, marginTop: 2 }}
                aria-expanded={showSignature}
                aria-controls={signatureId}
                onClick={() => setShowSignature(!showSignature)}
              >
                {showSignature ? '收起' : '展开'}
              </button>
            )}
          </div>
        )}

        {/* Layer 3: Single row of tabular-nums metrics */}
        <div className="profile-stats">
          <span className="profile-stat">
            <strong title={formatNumber(creator.archived_works)}>{formatCompact(creator.archived_works)}</strong>已归档
          </span>
          {!local && creator.reported_aweme_count != null && (
            <span className="profile-stat">
              <strong title={formatNumber(creator.reported_aweme_count)}>{formatCompact(creator.reported_aweme_count)}</strong>作品
            </span>
          )}
          {creator.follower_count != null && (
            <span className="profile-stat">
              <strong title={formatNumber(creator.follower_count)}>{formatCompact(creator.follower_count)}</strong>粉丝
            </span>
          )}
          {creator.unavailable_works > 0 && (
            <button type="button" className="profile-stat-btn" onClick={onUnavailable}>
              <strong>{formatCompact(creator.unavailable_works)}</strong>已留存
            </button>
          )}
        </div>

        {/* Strictly 1 Primary CTA button + 1 Ellipsis menu button */}
        {!readOnly && (
          <div className="profile-actions">
            {removed ? (
              <button
                type="button"
                className="button cta"
                disabled={action.pending}
                onClick={() => patch({ reactivate: true, sync_enabled: !local }, local ? '已恢复本地博主。' : '已恢复订阅。')}
              >
                {local ? '恢复博主' : '重新订阅'}
              </button>
            ) : local ? (
              <button type="button" className="button cta" onClick={onBind}>
                <Link2 size={15} />绑定主页
              </button>
            ) : (
              <button
                type="button"
                className="button cta"
                disabled={Boolean(syncIssue) || action.pending}
                title={syncIssue || (isUnavailable ? '重新检测主页' : '立即增量同步')}
                onClick={() => sync('incremental')}
              >
                <RefreshCw size={15} />{isUnavailable ? '重新检测' : '立即同步'}
              </button>
            )}

            <details ref={menuRef} className="popover creator-menu" onKeyDown={(event) => {
              if (event.key === 'Escape' && event.currentTarget.open) {
                event.preventDefault()
                event.stopPropagation()
                closeMenu()
                event.currentTarget.querySelector('summary')?.focus()
              }
            }}>
              <summary className="button subtle icon-button" aria-label="更多操作">
                <Ellipsis size={18} />
              </summary>
              <div className="popover-panel stack tight">
                {!removed && local && (
                  <Link className="button flat small" to={creatorImportHref(creator)} onClick={closeMenu}>向此博主导入作品</Link>
                )}
                {!removed && !local && (
                  <>
                    <button
                      type="button"
                      className="button flat small"
                      disabled={Boolean(syncIssue) || action.pending}
                      onClick={() => { closeMenu(); action.setError(undefined); setDialog('deep') }}
                    >
                      深度全量同步
                    </button>
                    <button
                      type="button"
                      className="button flat small"
                      disabled={action.pending}
                      onClick={() => {
                        closeMenu()
                        patch({ sync_enabled: !creator.sync_enabled }, creator.sync_enabled ? '已暂停自动同步。' : '已恢复自动同步。')
                      }}
                    >
                      {creator.sync_enabled ? <><PauseCircle size={14} />暂停同步</> : <><PlayCircle size={14} />恢复同步</>}
                    </button>
                    <Link className="button flat small" to={`/jobs?account_id=${creator.account_id}&trigger_scope=single_creator&creator_id=${creator.id}`} onClick={closeMenu}>
                      在任务台中同步
                    </Link>
                    {creator.sec_uid && <CopyButton value={creator.sec_uid} label="复制 sec_uid" />}
                    {home && <a className="button flat small" href={home} target="_blank" rel="noopener noreferrer">在抖音打开主页</a>}
                  </>
                )}
                {!removed && (
                  <button type="button" className="button flat small" onClick={() => {
                    closeMenu(); action.setError(undefined); setName(creator.nickname); setNote(creator.note ?? ''); setDialog('edit')
                  }}>
                    {local ? '编辑名称和备注' : '编辑备注'}
                  </button>
                )}
                {!removed && (
                  <button type="button" className="button flat small text-danger" onClick={() => {
                    closeMenu(); action.setError(undefined); setDialog('remove')
                  }}>
                    {removeLabel}
                  </button>
                )}
              </div>
            </details>
          </div>
        )}
      </header>

      {dialog === 'deep' && (
        <Dialog title="确认深度全量同步？" onClose={() => setDialog(undefined)} dismissible={!action.pending}>
          <div className="dialog-body stack">
            <p>深度全量同步会逐页遍历该博主的全部作品，可能耗时较长并增加平台风控风险，确认继续？</p>
            <ErrorNotice error={action.error} formatError={() => creatorError(action.error)} />
          </div>
          <footer className="actions" style={{ padding: '0 16px 16px' }}>
            <button type="button" className="button" disabled={action.pending} onClick={() => setDialog(undefined)}>取消</button>
            <button type="button" className="button cta" disabled={action.pending || Boolean(syncIssue)} onClick={() => { setDialog(undefined); sync('deep') }}>
              确认深度同步
            </button>
          </footer>
        </Dialog>
      )}

      {(dialog === 'edit' || dialog === 'remove') && (
        <Dialog title={dialog === 'edit' ? '编辑博主' : `${removeLabel}「${creator.nickname}」？`} onClose={() => setDialog(undefined)} dismissible={!action.pending}>
          <form onSubmit={(event) => {
            event.preventDefault()
            if (dialog === 'edit') {
              if (!local || name.trim()) patch({
                ...(local && name.trim() !== creator.nickname && { nickname: name.trim() }),
                note: note.trim() || null,
              }, '已保存博主资料。')
            } else {
              void action.run(async () => {
                await api.unsubscribeCreator(creator.id)
                refreshCreators()
                setDialog(undefined)
                notify(local ? '已归档本地博主。' : '已移出订阅，已归档的作品已保留。')
              })
            }
          }}>
            <div className="dialog-body stack">
              {dialog === 'edit' ? (
                <>
                  {local && <label className="field">名称<input required maxLength={256} value={name} onChange={(e) => setName(e.target.value)} disabled={action.pending} /></label>}
                  <label className="field">备注<textarea rows={3} maxLength={1024} value={note} onChange={(e) => setNote(e.target.value)} disabled={action.pending} /></label>
                </>
              ) : (
                <p>{local ? <>该博主将移到「已移出」列表，可随时恢复。已归档的 {formatNumber(creator.archived_works)} 件作品、媒体和原始数据会保留。</>
                  : <>将停止同步该博主的新作品。已归档的 {formatNumber(creator.archived_works)} 件作品、媒体和原始数据会保留，可随时重新订阅。</>}</p>
              )}
              <ErrorNotice error={action.error} formatError={() => creatorError(action.error)} />
            </div>
            <footer className="actions" style={{ padding: '0 16px 16px' }}>
              <button type="button" className="button" disabled={action.pending} onClick={() => setDialog(undefined)}>取消</button>
              <button type="submit" className="button cta" disabled={action.pending || (dialog === 'edit' && local && !name.trim())}>
                {dialog === 'edit' ? '保存' : removeLabel}
              </button>
            </footer>
          </form>
        </Dialog>
      )}
    </>
  )
}

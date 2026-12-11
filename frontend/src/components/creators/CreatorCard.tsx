import { Ellipsis, Film, Link2, PauseCircle, PlayCircle, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { CreatorView, JobView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { formatNumber } from '../../utils/format'
import { trustedShareUrl } from '../../utils/safety'
import { AccountBadge } from '../AccountBadge'
import { refreshAfterJob, useVault } from '../Layout/VaultProvider'
import { SyncMenu } from '../SyncMenu'
import { Avatar, CopyButton, Dialog, ErrorNotice, MediaImage, Pill, Time } from '../ui'
import { creatorAccount, creatorAccountIssue, creatorError, creatorHref, creatorImportHref, creatorJob, creatorLastSync, creatorStatus, creatorUnavailable, refreshCreators } from './creatorStatus'

export function CreatorStatePill({ creator, job }: { creator: CreatorView; job?: JobView }) {
  const { label, tone, icon: Icon, className, dot } = creatorStatus(creator, job)
  return <Pill tone={tone} dot={dot} className={className}>{Icon && <Icon size={12} aria-hidden="true" />}{label}</Pill>
}

export function CreatorCoverage({ creator }: { creator: CreatorView }) {
  const reported = creator.reported_aweme_count
  if (!reported || creator.kind === 'local') return null
  const ratio = Math.min(1, creator.archived_works / reported)
  return <div className={`coverage ${ratio === 1 && creator.state === 'active' ? 'covered' : ''}`} aria-hidden="true">
    <i style={{ transform: `scaleX(${ratio})` }} /></div>
}

export function CreatorTime({ creator, job }: { creator: CreatorView; job?: JobView }) {
  const lastSync = creatorLastSync(creator)
  if (job?.status === 'running') return <>同步中{job.pages_fetched > 0 && ` · 第 ${job.pages_fetched} 页`}</>
  if (job?.status === 'queued') return <>等待同步</>
  if (creator.unsubscribed_at) return <>{creator.kind === 'local' ? '归档于' : '移出于'} <Time value={creator.unsubscribed_at} mode="relative" /></>
  if (creator.kind === 'local') return creator.last_import_at ? <>导入于 <Time value={creator.last_import_at} mode="relative" /></> : <>尚未导入</>
  return lastSync ? <>同步于 <Time value={lastSync} mode="relative" /></> : <>尚未同步</>
}

export function CreatorActions({ creator, detail = false, onBind }: { creator: CreatorView; detail?: boolean; onBind?: () => void }) {
  const { accountMap, listJobForAccount, notify, updateJob, writePause } = useVault()
  const action = useAction()
  const [dialog, setDialog] = useState<'edit' | 'remove'>()
  const [name, setName] = useState(creator.nickname)
  const [note, setNote] = useState(creator.note ?? '')
  const [confirmDeep, setConfirmDeep] = useState(false)
  const menu = useRef<HTMLDetailsElement>(null)
  const deepConfirmButton = useRef<HTMLButtonElement>(null)
  const local = creator.kind === 'local'
  const removed = creator.state === 'unsubscribed'
  const unavailable = creatorUnavailable(creator)
  const readOnly = Boolean(creator.account_archived_at) || creator.state === 'merged'
  const syncIssue = writePause?.message ?? (creatorAccountIssue(accountMap.get(creator.account_id)) ||
    (listJobForAccount(creator.account_id) ? '已有列表同步任务' : undefined))
  const bind = () => { if (onBind) onBind() }
  useEffect(() => {
    if (confirmDeep) deepConfirmButton.current?.focus()
  }, [confirmDeep])
  if (readOnly) return null
  const home = creator.sec_uid ? trustedShareUrl(`https://www.douyin.com/user/${encodeURIComponent(creator.sec_uid)}`) : null

  function closeMenu() {
    if (menu.current) menu.current.open = false
    setConfirmDeep(false)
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
  const toggleLabel = `${creator.sync_enabled ? '暂停同步' : '恢复同步'} ${creator.nickname}`
  const removeLabel = local ? '归档本地博主' : '移出订阅'
  const toggle = <button type="button" className={detail ? 'button' : 'button flat icon-button creator-quick'}
    disabled={action.pending} aria-label={toggleLabel} title={toggleLabel}
    onClick={() => patch({ sync_enabled: !creator.sync_enabled }, creator.sync_enabled ? '已暂停自动同步，可随时恢复。' : '已恢复自动同步。')}>
    {creator.sync_enabled ? <PauseCircle size={16} /> : <PlayCircle size={16} />}
    {detail && (creator.sync_enabled ? '暂停同步' : '恢复同步')}
  </button>
  return <div className="row wrap creator-card-actions" role="group" aria-label="博主操作">
    {removed ? <button type="button" className="button small" disabled={action.pending}
      onClick={() => patch({ reactivate: true, sync_enabled: !local }, local ? '已恢复本地博主。' : '已恢复订阅。')}>{local ? '恢复博主' : '重新订阅'}</button>
      : local ? <button type="button" className={detail ? 'button primary small' : 'button flat icon-button'}
        aria-label={`为 ${creator.nickname} 绑定抖音主页`} title="绑定抖音主页" onClick={bind}><Link2 size={15} />{detail && '绑定抖音主页'}</button>
      : detail ? <><SyncMenu scope="single_creator" accountId={creator.account_id} creatorId={creator.id}
        blocked={unavailable ? '抖音主页不可访问，作品已留存' : syncIssue} />{toggle}</>
      : !unavailable && (creator.sync_enabled ? <span className="creator-quick"><SyncMenu accountId={creator.account_id}
        creatorId={creator.id} quick iconLabel={`增量同步 ${creator.nickname}`} blocked={syncIssue} /></span> : toggle)}
    {(!removed || !detail) && <details ref={menu} className="popover creator-menu" onToggle={(event) => {
      if (!event.currentTarget.open) setConfirmDeep(false)
    }} onKeyDown={(event) => {
      if (event.key !== 'Escape' || !event.currentTarget.open) return
      event.preventDefault()
      event.stopPropagation()
      if (confirmDeep) { setConfirmDeep(false); menu.current?.querySelector('summary')?.focus() }
      else { closeMenu(); menu.current?.querySelector('summary')?.focus() }
    }}>
      <summary className="button flat icon-button" aria-label={`${creator.nickname}的更多操作`}><Ellipsis size={18} /></summary>
      <div className="popover-panel stack tight">
        {confirmDeep ? <>
          <p className="text-warn">深度全量会遍历全部作品，请求较多。</p>
          <button ref={deepConfirmButton} type="button" className="button primary small" disabled={Boolean(syncIssue) || action.pending}
            title={syncIssue} onClick={() => sync('deep')}>确认深度全量</button>
          <button type="button" className="button flat small" onClick={() => { setConfirmDeep(false); menu.current?.querySelector('summary')?.focus() }}>返回</button>
        </> : <>
          {!detail && <Link className="button flat small" to={creatorHref(creator.id)}>进入作品</Link>}
          {!removed && local && <><button type="button" className="button flat small" onClick={() => { closeMenu(); bind() }}>绑定抖音主页</button>
            <Link className="button flat small" to={creatorImportHref(creator)}>向此博主导入作品</Link></>}
          {!removed && !local && <>
            {(!detail || unavailable) && <button type="button" className="button flat small" disabled={Boolean(syncIssue) || action.pending}
              title={syncIssue} onClick={() => sync('incremental')}>{unavailable ? '重新检测主页' : '增量同步'}</button>}
            {!detail && !unavailable && <button type="button" className="button flat small" disabled={Boolean(syncIssue) || action.pending}
              title={syncIssue} onClick={() => setConfirmDeep(true)}>深度全量</button>}
            {!detail && <button type="button" className="button flat small" disabled={action.pending} onClick={() => {
              closeMenu()
              patch({ sync_enabled: !creator.sync_enabled }, creator.sync_enabled ? '已暂停自动同步。' : '已恢复自动同步。')
            }}>{creator.sync_enabled ? '暂停同步' : '恢复同步'}</button>}
            {detail && <Link className="button flat small" to={`/jobs?account_id=${creator.account_id}&trigger_scope=single_creator&creator_id=${creator.id}`}>在任务台中同步</Link>}
            {detail && creator.sec_uid && <CopyButton value={creator.sec_uid} label="复制 sec_uid" />}
            {detail && home && <a className="button flat small" href={home} target="_blank" rel="noopener noreferrer">在抖音打开主页</a>}
          </>}
          {!removed && <button type="button" className="button flat small" onClick={() => {
            closeMenu(); action.setError(undefined); setName(creator.nickname); setNote(creator.note ?? ''); setDialog('edit')
          }}>{local ? '编辑名称和备注' : '编辑备注'}</button>}
          {!removed && <button type="button" className="button flat small" onClick={() => { closeMenu(); action.setError(undefined); setDialog('remove') }}>{removeLabel}</button>}
        </>}
      </div>
    </details>}
    {dialog && <Dialog title={dialog === 'edit' ? '编辑博主' : `${removeLabel}「${creator.nickname}」？`} onClose={() => setDialog(undefined)} dismissible={!action.pending}>
      <form onSubmit={(event) => {
        event.preventDefault()
        if (dialog === 'edit') {
          if (!local || name.trim()) patch({ ...(local && name.trim() !== creator.nickname && { nickname: name.trim() }),
            note: note.trim() || null }, '已保存博主资料。')
        } else void action.run(async () => {
          await api.unsubscribeCreator(creator.id)
          refreshCreators()
          setDialog(undefined)
          notify(local ? '已归档本地博主。' : '已移出订阅，已归档的作品已保留。')
        })
      }}>
        <div className="dialog-body stack">
          {dialog === 'edit' ? <>
            {local && <label className="field">名称<input required maxLength={256} value={name} onChange={(event) => setName(event.target.value)} disabled={action.pending} /></label>}
            <label className="field">备注<textarea rows={3} maxLength={1024} value={note} onChange={(event) => setNote(event.target.value)} disabled={action.pending} /></label>
          </> : <p>{local ? <>该博主将移到「已移出」列表，可随时恢复。已归档的 {formatNumber(creator.archived_works)} 件作品、媒体和原始数据会保留。</>
            : <>将停止同步该博主的新作品。已归档的 {formatNumber(creator.archived_works)} 件作品、媒体和原始数据会保留，可随时重新订阅。</>}</p>}
          <ErrorNotice error={action.error} formatError={() => creatorError(action.error)} />
        </div>
        <footer className="dialog-actions"><button type="button" className="button" disabled={action.pending} onClick={() => setDialog(undefined)}>取消</button>
          <button type="submit" className="button primary" disabled={action.pending || (dialog === 'edit' && local && !name.trim())}>
            {dialog === 'edit' ? '保存' : removeLabel}</button></footer>
      </form>
    </Dialog>}
  </div>
}

export function CreatorCard({ creator, showAccount, onBind }: { creator: CreatorView; showAccount?: boolean; onBind: () => void }) {
  const { runningJobs } = useVault()
  const job = creatorJob(creator, runningJobs)
  const covers = creator.cover_thumb_urls.slice(0, 3)
  const id = `creator-${creator.id}-name`
  return <article className="creator-card" aria-labelledby={id}>
    <div className={`creator-strip ${creator.state === 'unsubscribed' ? 'collection-removed' : ''}`} aria-hidden="true">
      {covers.length ? Array.from({ length: 3 }, (_, index) => <div key={index}><MediaImage url={covers[index]} alt="" lazy /></div>)
        : <Film className="creator-strip-empty" size={26} />}
      {creator.unavailable_works > 0 && <span className="cover-pill cover-top-right cover-preserved" title="失效作品已留存">
        <ShieldCheck size={12} />{formatNumber(creator.unavailable_works)}
      </span>}
    </div>
    <div className="creator-caption">
      <Avatar name={creator.nickname} url={creator.avatar_url} size={52} />
      <h2 id={id} className="truncate" title={creator.nickname}><Link className="creator-card-link" to={creatorHref(creator.id)}>{creator.nickname}</Link></h2>
      <p className="subtle truncate">{creator.unique_id ? `@${creator.unique_id}` : creator.kind === 'local' ? '仅本地导入作品' : '抖音号未公开'}</p>
      <p className="creator-signature muted truncate" title={creator.signature ?? undefined}>{creator.signature || '暂无签名'}</p>
      <div className="row wrap creator-pills"><CreatorStatePill creator={creator} job={job} />
        {showAccount && <AccountBadge account={creatorAccount(creator)} size="sm" label />}</div>
      <p className="creator-count tabular-nums" title="上游总数可能包含尚未回填或不可见的作品">
        {formatNumber(creator.archived_works)}{creator.kind === 'online' && ` / ${formatNumber(creator.reported_aweme_count)}`} 已归档</p>
      <CreatorCoverage creator={creator} />
      <div className="spread wrap creator-card-foot">
        <small className="subtle"><CreatorTime creator={creator} job={job} /></small>
        <CreatorActions creator={creator} onBind={onBind} />
      </div>
    </div>
  </article>
}

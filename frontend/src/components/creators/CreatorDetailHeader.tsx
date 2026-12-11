import { Link2, ShieldCheck } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { CreatorView } from '../../api/types'
import { formatNumber } from '../../utils/format'
import { AccountBadge } from '../AccountBadge'
import { useVault } from '../Layout/VaultProvider'
import { Avatar } from '../ui'
import { CreatorActions, CreatorCoverage, CreatorStatePill, CreatorTime } from './CreatorCard'
import { creatorAccount, creatorAccountIssue, creatorJob } from './creatorStatus'
import { accountCookieLink } from '../../utils/accounts'

export function CreatorDetailHeader({ creator, heading, onBind, onUnavailable }: {
  creator: CreatorView; heading: string; onBind: () => void; onUnavailable: () => void
}) {
  const { showAccountContext, runningJobs, accountMap } = useVault()
  const [showSignature, setShowSignature] = useState(false)
  const [signatureOverflow, setSignatureOverflow] = useState(false)
  const signatureRef = useRef<HTMLParagraphElement>(null)
  const signatureId = useId()
  const job = creatorJob(creator, runningJobs)
  const accountIssue = creatorAccountIssue(accountMap.get(creator.account_id))
  useEffect(() => {
    const element = signatureRef.current
    if (!element || showSignature) return
    const measure = () => setSignatureOverflow(element.scrollHeight > element.clientHeight)
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [creator.signature, showSignature])
  return <header className="panel creator-hero">
    <Avatar url={creator.avatar_url} name={creator.nickname} size={72} />
    <div className="creator-identity stack tight">
      <div className="row wrap"><h1 id={heading} className="truncate" title={creator.nickname}>{creator.nickname}</h1>
        <CreatorStatePill creator={creator} job={job} />
        {showAccountContext && <AccountBadge account={creatorAccount(creator)} label />}</div>
      <p className="muted">{creator.unique_id ? `@${creator.unique_id}` : creator.kind === 'local' ? '仅本地导入作品' : '抖音号未公开'}</p>
      {creator.signature && <div>
        <p id={signatureId} ref={signatureRef} className={showSignature ? 'break-text' : 'creator-signature-preview'}>{creator.signature}</p>
        {(showSignature || signatureOverflow) && <button type="button" className="text-button" aria-expanded={showSignature} aria-controls={signatureId}
          onClick={() => setShowSignature(!showSignature)}>{showSignature ? '收起' : '展开'}</button>}
      </div>}
      {creator.note && <p className="muted break-text">备注 · {creator.note}</p>}
    </div>
    <CreatorActions creator={creator} detail onBind={onBind} />
    <div className="creator-hero-stats row wrap muted tabular-nums">
      <span>已归档 {formatNumber(creator.archived_works)}{creator.kind === 'online' && ` / 上游 ${formatNumber(creator.reported_aweme_count)}`}</span>
      <CreatorCoverage creator={creator} />
      {creator.unavailable_works > 0 && <button type="button" className="text-button preserved-text" onClick={onUnavailable}>
        <ShieldCheck size={15} />失效已留存 {formatNumber(creator.unavailable_works)}</button>}
      <span><CreatorTime creator={creator} job={job} /></span>
      {accountIssue && !creator.account_archived_at && <Link className="text-button text-warn" title={accountIssue} to={accountCookieLink(creator.account_id)}>账号需处理 →</Link>}
    </div>
    {creator.kind === 'local' && creator.state === 'active' && !creator.account_archived_at &&
      <div className="creator-upgrade-hint spread wrap">绑定抖音主页后可同步新作品。已有 {formatNumber(creator.total_works)} 件作品会保留。
        <button type="button" className="text-button" onClick={onBind}><Link2 size={14} />绑定抖音主页</button>
      </div>}
    {creator.state === 'unsubscribed' && <p className="notice tone-neutral creator-upgrade-hint">
      {creator.kind === 'local' ? '该博主已归档。' : '已停止同步。'}已归档的作品与原始数据会保留。
    </p>}
  </header>
}

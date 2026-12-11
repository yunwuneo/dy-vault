import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { AccountView, ResolveCreatorView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { accountCookieLink } from '../../utils/accounts'
import { ErrorNotice } from '../ui'
import { useVault } from '../Layout/VaultProvider'
import { CreatorPreviewCard } from './CreatorPreviewCard'
import { creatorAccountIssue, creatorError, creatorHref, followingStopped, refreshCreators } from './creatorStatus'

export function LinkTab({ account, action, onBind, onIngest }: {
  account?: AccountView; action: ReturnType<typeof useAction>;
  onBind: (id: number, text: string) => void; onIngest: (text: string) => void
}) {
  const { notify } = useVault()
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<{ input: string; profile: ResolveCreatorView }>()
  const [sync, setSync] = useState(true)
  const [result, setResult] = useState<{ id: number; name: string; jobId: number | null }>()
  const input = text.trim()
  const active = preview?.input === input ? preview.profile : undefined
  const existing = active?.existing_creator
  const local = active?.local_match_creator
  const inaccessible = active?.is_private || active?.is_banned
  const accountIssue = creatorAccountIssue(account)
  const ready = Boolean(account && !accountIssue && input && existing?.state !== 'active' && !action.pending)
  function submit() {
    if (!ready || !account) return
    void action.run(async () => {
      if (!active) {
        setPreview({ input, profile: await api.resolveCreator({ account_id: account.id, input_text: input }) })
        return
      }
      const response = await api.createCreator({ account_id: account.id, input_text: input, sync_now: sync && !inaccessible })
      refreshCreators()
      if (response.sync_enqueue_error) notify('博主已添加，同步暂未入队，可稍后手动同步。', 'warn')
      setResult({ id: response.creator.id, name: response.creator.nickname, jobId: response.job_id })
    })
  }
  if (result) return <div className="stack"><p className="notice tone-ok">已订阅「{result.name}」{result.jobId && ` · 同步任务 #${result.jobId} 已入队`}</p>
    <div className="row wrap"><button type="button" className="button" onClick={() => { setText(''); setPreview(undefined); setResult(undefined) }}>继续添加</button>
      <Link className="button primary" to={creatorHref(result.id)}>查看博主</Link></div></div>
  return <form className="stack" onSubmit={(event) => { event.preventDefault(); submit() }} onKeyDown={(event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault()
      if (local && !action.pending) onBind(local.id, input)
      else submit()
    }
  }}>
    <label className="field">主页链接、分享口令或 sec_uid
      <textarea rows={3} maxLength={2048} value={text} readOnly={action.pending} onChange={(event) => { setText(event.target.value); action.setError(undefined) }} />
    </label>
    <div className="spread wrap"><small className="muted">支持抖音主页短链和 App 分享口令。</small>
      {navigator.clipboard?.readText && <button type="button" className="button small" disabled={action.pending} onClick={() => {
        void navigator.clipboard.readText().then((value) => { setText(value.slice(0, 2048)); action.setError(undefined) })
          .catch(() => notify('无法读取剪贴板，请手动粘贴。', 'warn'))
      }}>粘贴剪贴板</button>}</div>
    {accountIssue && <p className="notice tone-warn">{accountIssue} {account && <Link to={accountCookieLink(account.id)}>账号设置</Link>}</p>}
    {preview && <div className={active ? undefined : 'creator-stale-preview'}><CreatorPreviewCard profile={preview.profile} /></div>}
    {preview && !active && <small className="muted">内容已修改，请重新解析。</small>}
    <ErrorNotice error={action.error} formatError={() => creatorError(action.error)} />
    {Boolean(action.error) && /douyin\.com\/(?:video|note)\//i.test(input) && <div className="notice tone-neutral">这是一条作品链接。 <button type="button" className="text-button" onClick={() => onIngest(input)}>改用单链归档</button></div>}
    {followingStopped(action.error) && account && <Link to={accountCookieLink(account.id)}>前往设置更新 Cookie</Link>}
    <footer className="creator-modal-footer spread wrap">
      {active && existing?.state !== 'active' && <label className="checkbox"><input type="checkbox" disabled={inaccessible || action.pending}
        checked={sync && !inaccessible} onChange={(event) => setSync(event.target.checked)} />添加后立即开始增量同步</label>}
      <div className="row wrap creator-footer-actions">{preview && <button type="button" className="button" disabled={action.pending} onClick={() => {
        setText(''); setPreview(undefined); action.setError(undefined)
      }}>重新输入</button>}
        {existing?.state !== 'active' && <button type="submit" className={local ? 'button' : 'button primary'} title={local ? undefined : '⌘/Ctrl + Enter'} disabled={!ready}>
          {action.pending ? '正在处理…' : !active ? '解析预览' : existing ? '重新订阅' : active.local_match_creator ? '新建独立在线博主' : '添加博主'}
        </button>}
        {local && <button type="button" className="button primary" title="⌘/Ctrl + Enter" disabled={action.pending}
          onClick={() => onBind(local.id, input)}>绑定到本地博主「{local.nickname}」</button>}
        {!local && existing?.state === 'active' && <Link className="button primary" to={creatorHref(existing.id)}>查看已订阅博主</Link>}
      </div>
    </footer>
  </form>
}

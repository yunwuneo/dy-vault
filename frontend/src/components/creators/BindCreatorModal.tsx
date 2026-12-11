import { Check } from 'lucide-react'
import { useId, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { CreatorView, ResolveCreatorView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { accountCookieLink } from '../../utils/accounts'
import { useVault } from '../Layout/VaultProvider'
import { Dialog, ErrorNotice } from '../ui'
import { CreatorMergePreview } from './CreatorMergePreview'
import { CreatorPicker } from './CreatorPicker'
import { CreatorPreviewCard } from './CreatorPreviewCard'
import { creatorAccountIssue, creatorError, creatorHref, followingStopped, refreshCreators } from './creatorStatus'

const steps = ['输入或选择', '确认预览', '完成']

export function CreatorBindRoute({ creator, ...props }: Parameters<typeof BindCreatorModal>[0]) {
  const [source] = useState(creator.kind === 'local' && creator.state === 'active' && !creator.account_archived_at ? creator : undefined)
  return source ? <BindCreatorModal creator={source} {...props} /> : null
}

function BindCreatorModal({ creator, onClose, initialText = '' }: { creator: CreatorView; onClose: () => void; initialText?: string }) {
  const { accountMap, notify } = useVault()
  const navigate = useNavigate()
  const action = useAction()
  const [method, setMethod] = useState<'bind' | 'merge'>('bind')
  const [input, setInput] = useState(initialText)
  const [preview, setPreview] = useState<ResolveCreatorView>()
  const [target, setTarget] = useState<CreatorView>()
  const [confirmed, setConfirmed] = useState(false)
  const [keepName, setKeepName] = useState(false)
  const [sync, setSync] = useState(true)
  const [result, setResult] = useState<CreatorView>()
  const confirmDescription = useId()
  const accountIssue = creatorAccountIssue(accountMap.get(creator.account_id))
  const destination = method === 'merge' ? target : preview?.existing_creator
  const merging = Boolean(destination)
  const inaccessible = preview?.is_private || preview?.is_banned
  const needsResolution = method === 'bind' && !preview
  const ready = !action.pending && (method === 'merge'
    ? Boolean(target && confirmed) : !accountIssue && Boolean(input.trim()) && (!merging || confirmed))
  const stage = result ? 2 : (method === 'bind' ? preview : target) ? 1 : 0
  const progress = <ol className="ingest-steps" aria-label="绑定进度">{steps.map((step, index) =>
    <li key={step} className={index <= stage ? 'reached' : ''} aria-current={index === stage ? 'step' : undefined}>
      <span>{index < stage || result ? <Check size={14} /> : index + 1}</span>{step}
    </li>)}</ol>

  function submit() {
    if (!ready) return
    void action.run(async () => {
      if (needsResolution) {
        setPreview(await api.resolveCreator({ account_id: creator.account_id, bind_creator_id: creator.id, input_text: input.trim() }))
        return
      }
      const outcome = method === 'merge' ? await api.mergeCreator(creator.id, target!.id)
        : await api.bindCreator(creator.id, { input_text: input.trim(), merge_if_exists: merging,
          keep_local_nickname: keepName, sync_now: sync && !inaccessible })
      refreshCreators()
      const enqueueError = 'sync_enqueue_error' in outcome ? outcome.sync_enqueue_error : null
      if (outcome.merged_from_creator_id) {
        notify(`已合并到「${outcome.creator.nickname}」${enqueueError ? '，同步未入队，可稍后手动同步' : ''}`, enqueueError ? 'warn' : 'ok')
        void navigate(creatorHref(outcome.creator.id), { replace: true })
      } else {
        if (enqueueError) notify('主页已绑定，任务暂未入队，可稍后手动同步。', 'warn')
        setResult(outcome.creator)
      }
    })
  }

  return <Dialog title="绑定抖音主页" className="creator-bind-dialog" onClose={onClose} dismissible={!action.pending}>
    {result ? <div className="dialog-body stack">{progress}<p className="notice tone-ok">已绑定「{result.nickname}」的抖音主页。</p>
      <button type="button" className="button primary" onClick={() => void navigate(creatorHref(result.id), { replace: true })}>查看博主</button></div>
      : <form onSubmit={(event) => { event.preventDefault(); submit() }} onKeyDown={(event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); submit() }
      }}>
        <div className="dialog-body stack">
          {progress}
          <div className="segmented" role="group" aria-label="绑定方式">
            <button type="button" className={method === 'bind' ? 'selected' : ''} disabled={action.pending} aria-pressed={method === 'bind'} onClick={() => { setMethod('bind'); setConfirmed(false); action.setError(undefined) }}>绑定主页</button>
            <button type="button" className={method === 'merge' ? 'selected' : ''} disabled={action.pending} aria-pressed={method === 'merge'} onClick={() => { setMethod('merge'); setConfirmed(false); action.setError(undefined) }}>合并到已有博主</button>
          </div>
          {method === 'bind' ? <>
            <label className="field">主页链接、分享口令或 sec_uid
              <textarea rows={3} maxLength={2048} value={input} readOnly={action.pending} onChange={(event) => {
                setInput(event.target.value); setPreview(undefined); setConfirmed(false); action.setError(undefined)
              }} />
            </label>
            {accountIssue && <p className="notice tone-warn">{accountIssue} <Link to={accountCookieLink(creator.account_id)}>账号设置</Link></p>}
            {preview && <><CreatorPreviewCard profile={preview} />
              <CreatorMergePreview source={creator} target={destination ?? { nickname: preview.nickname, avatar_url: preview.avatar_preview_url }}
                sourceCount={preview.source_works_count} overlap={preview.overlap_works_count} />
              {!merging && <label className="checkbox"><input type="checkbox" checked={keepName} onChange={(event) => setKeepName(event.target.checked)} />保留本地昵称</label>}
              <label className="checkbox"><input type="checkbox" disabled={inaccessible} checked={sync && !inaccessible}
                onChange={(event) => setSync(event.target.checked)} />绑定后立即开始增量同步</label>
            </>}
          </> : <>
            <CreatorPicker accountId={creator.account_id} excludeId={creator.id} disabled={action.pending}
              value={target?.id} onChange={(_, item) => { setTarget(item); setConfirmed(false) }} />
            {target && <CreatorMergePreview source={creator} target={target} />}
          </>}
          {merging && <div className="notice tone-warn">
            <label className="checkbox"><input type="checkbox" checked={confirmed} aria-describedby={confirmDescription}
              onChange={(event) => setConfirmed(event.target.checked)} />我已了解合并后果</label>
            <small id={confirmDescription}>合并后原博主条目将被移除且无法拆分。</small>
          </div>}
          <ErrorNotice error={action.error} formatError={() => creatorError(action.error)} />
          {method === 'bind' && action.error instanceof ApiError && action.error.code === 'CONFLICT_CREATOR_DUPLICATE' &&
            <button type="button" className="button small fit" onClick={() => { setPreview(undefined); setConfirmed(false); action.setError(undefined) }}>重新解析以查看合并目标</button>}
          {followingStopped(action.error) && <Link className="text-button" to={accountCookieLink(creator.account_id)}>前往设置更新 Cookie</Link>}
        </div>
        <footer className="dialog-actions"><button type="button" className="button" onClick={onClose} disabled={action.pending}>取消</button>
          <button type="submit" className="button primary" disabled={!ready} title="⌘/Ctrl + Enter"
            aria-describedby={merging ? confirmDescription : undefined}>
            {action.pending ? '正在处理…' : needsResolution ? '解析预览' : merging ? '确认合并' : '确认绑定'}
          </button></footer>
      </form>}
  </Dialog>
}

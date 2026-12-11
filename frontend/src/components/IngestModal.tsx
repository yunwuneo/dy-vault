import { Check, Clipboard, Link2, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { IngestView } from '../api/types'
import { useAction } from '../hooks/useAction'
import { useResource } from '../hooks/useResource'
import { invalidate, onStream } from '../stores/updates'
import { accountCookieLink, accountLabel, accountSettingsLink, pickActiveAccount, withAccountParam } from '../utils/accounts'
import { AccountSelect } from './AccountSelect'
import { accountLabels, activeJob, errorText, jobLabels, statusTone } from '../utils/labels'
import { refreshAfterJob, useVault } from './Layout/VaultProvider'
import { Disclosure } from './Disclosure'
import { CopyButton, Dialog, ErrorNotice, Pill, WorkProgress } from './ui'

const steps = ['已入队', '抓取元数据', '下载媒体', '归档完成']
const settings = '/settings?action=import-cookie'
const accountSettingsErrors = new Set(['ACCOUNT_VERIFICATION_REQUIRED', 'ACCOUNT_PAUSED', 'ACCOUNT_ARCHIVED'])

function IngestResult({ result, accountId, onClose, again }: { result: IngestView; accountId?: number; onClose: () => void; again: () => void }) {
  const queued = result.status === 'queued'
  const jobId = queued ? result.job_id : null
  const workId = result.work_id
  const job = useResource(jobId == null ? null : String(jobId), (signal) => api.job(jobId!, signal), `job:${jobId}`)
  const work = useResource(queued ? String(workId) : null, (signal) => api.work(workId, signal), `work:${workId}`)
  const [archived, setArchived] = useState(false)
  const { mutate } = job
  useEffect(() => onStream('job.updated', (view) => {
    if (view.id === jobId) mutate(() => view)
  }), [jobId, mutate])
  useEffect(() => onStream('work.archived', (event) => {
    if (event.work_id === workId && event.archive_status === 'archived') setArchived(true)
  }), [workId])
  const current = job.data
  const complete = !queued || archived || work.data?.archive_status === 'archived'
  const terminal = current && !activeJob(current.status)
  const problem = !complete && terminal && current.status !== 'succeeded'
  const failureMessage = current?.error_message && /\p{Script=Han}/u.test(current.error_message)
    && (!current.error_code || !current.error_message.includes(current.error_code))
    ? current.error_message : current ? jobLabels[current.status] : ''
  const recoveryLink = current && (current.status === 'paused_verification' || accountSettingsErrors.has(current.error_code ?? '')
    ? accountSettingsLink(current.account_id) : current.status === 'paused_auth' ? accountCookieLink(current.account_id) : undefined)
  const stage = complete ? 3
    : work.data?.archive_status === 'downloading' || current?.current_stage === 'downloading' || (current?.assets_downloaded ?? 0) > 0 ? 2
      : current?.status === 'running' ? 1 : 0
  const detail = <Link className="button primary" to={withAccountParam(`/works/${workId}`, accountId)} onClick={onClose}>查看作品详情</Link>

  return <div className="dialog-body stack">
    {complete ? <div className="notice tone-ok result-summary" role="status"><Check size={19} /><div>
      <strong>{result.status === 'already_archived' ? '作品已在本地完整归档'
        : result.status === 'relation_added' ? '已补充「手动入库」来源记录' : '作品归档完成'}</strong>
      <p className="mono">{result.aweme_id}</p>
    </div></div> : <div className="stack" aria-live="polite">
      <div className="spread wrap"><span className="mono">作品 {result.aweme_id}</span>
        <Pill tone={statusTone(current?.status ?? 'queued')} dot>{current ? jobLabels[current.status] : '已入队'}</Pill></div>
      <ol className="ingest-steps">{steps.map((step, index) => <li key={step} className={index <= stage ? 'reached' : ''}
        aria-current={index === stage ? 'step' : undefined}><span>{index < stage || complete ? <Check size={14} /> : index + 1}</span>{step}</li>)}</ol>
      <WorkProgress id={workId} />
      {problem && <div className={`notice tone-${statusTone(current.status)}`} role="alert">
        <div>{current.error_code ? errorText(current.error_code, failureMessage) : failureMessage}</div>
        {(current.error_code || (current.error_message && current.error_message !== failureMessage)) &&
          <Disclosure key={current.error_code} variant="inline" title="详情" className="error-details" lazy>
            <div className="stack tight">
              {current.error_code && <div className="row wrap"><small className="mono error-code">错误码：{current.error_code}</small>
                <CopyButton value={current.error_code} label="复制错误码" iconOnly /></div>}
              {current.error_message && current.error_message !== failureMessage && <p className="break-text">{current.error_message}</p>}
            </div>
          </Disclosure>}
        {recoveryLink && <Link className="button small" to={recoveryLink} onClick={onClose}>处理账号状态</Link>}
        {(current.error_code === 'DISK_SPACE_LOW' || current.error_code?.startsWith('STORAGE_')) &&
          <Link className="button small" to="/settings#storage" onClick={onClose}>查看存储设置</Link>}
      </div>}
      {terminal && current.status === 'succeeded' && work.data && <p className="muted">
        {work.data.archive_status === 'metadata_only' ? '任务完成，已保存元数据存根。' : '任务完成，可查看作品与已保存的资产。'}
      </p>}
      <ErrorNotice error={job.error ?? work.error} retry={() => { job.reload(); work.reload() }} />
    </div>}
    <div className="actions wrap">
      {complete ? <><button type="button" className="button" onClick={again}><Plus size={15} />继续归档</button>{detail}</>
        : <><button type="button" className="button" onClick={onClose}>{terminal ? '关闭' : '后台继续'}</button>
          <Link className="button" to={withAccountParam(jobId == null ? '/jobs' : `/jobs?job_id=${jobId}#history`, accountId)} onClick={onClose}>前往任务台</Link>
          {terminal && detail}</>}
    </div>
  </div>
}

export function IngestModal({ onClose, initialText = '' }: { onClose: () => void; initialText?: string }) {
  const { activeAccounts, selectedAccountId, selectedAccount, accounts, listJobForAccount, updateJob, showAccountContext, writePause } = useVault()
  const [chosenId, setChosenId] = useState<number>()
  const preferredId = chosenId ?? selectedAccountId
  const account = activeAccounts.find(({ id }) => id === chosenId) ?? pickActiveAccount(activeAccounts, selectedAccountId)
  const listJob = account && listJobForAccount(account.id)
  const [submittedAccountId, setSubmittedAccountId] = useState<number>()
  const [value, setValue] = useState(initialText)
  const [result, setResult] = useState<IngestView>()
  const [clipboardHint, setClipboardHint] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const action = useAction()
  const blocked = !account
  const errorCode = action.error instanceof ApiError ? action.error.code : undefined
  const storageError = errorCode === 'DISK_SPACE_LOW' || errorCode?.startsWith('STORAGE_')
  const errorAction = storageError ? '/settings#storage'
    : errorCode?.startsWith('ACCOUNT_') ? submittedAccountId === undefined ? settings
      : accountSettingsErrors.has(errorCode) ? accountSettingsLink(submittedAccountId) : accountCookieLink(submittedAccountId) : undefined
  const selectedSettings = selectedAccount
    ? (selectedAccount.is_archived || selectedAccount.auth_status === 'verification_required' || selectedAccount.auth_status === 'paused_manual'
      ? accountSettingsLink(selectedAccount.id) : accountCookieLink(selectedAccount.id)) : '/settings#account'
  const submit = () => action.run(async () => {
    if (!account || writePause || !value.trim()) return
    setSubmittedAccountId(account.id)
    try {
      const view = await api.ingest(account.id, value.trim())
      setValue('')
      setResult(view)
      invalidate('stats', 'library')
      refreshAfterJob()
      if (view.job_id !== null) {
        void api.job(view.job_id).then(updateJob).catch(() => undefined)
      }
    } catch (error) {
      input.current?.focus()
      throw error
    }
  })
  async function paste() {
    try {
      setValue((await navigator.clipboard.readText()).slice(0, 16384))
      setClipboardHint(false)
    } catch { setClipboardHint(true) }
    input.current?.focus()
  }
  return <Dialog title="单链归档" className="ingest-dialog" onClose={onClose} dismissible={!action.pending}>
    {result ? <IngestResult key={result.work_id} result={result} accountId={showAccountContext ? submittedAccountId : undefined} onClose={onClose} again={() => setResult(undefined)} />
      : <form ref={form} className="dialog-body stack" onSubmit={(event) => { event.preventDefault(); void submit() }}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); form.current?.requestSubmit() }
        }}>
        {writePause && <p className={`notice tone-${writePause.tone}`} role="status">
          {writePause.message}单链归档。
        </p>}
        {blocked ? <><div className="notice tone-warn">
          <span>{accounts.loading ? '正在读取账号状态…' : selectedAccount?.is_archived ? '账号已归档 · 只读'
            : selectedAccount ? `账号状态 · ${accountLabels[selectedAccount.auth_status]}` : '请先配置抖音账号并导入 Cookie。'}</span>
          {!accounts.loading && <Link className="button small" to={selectedSettings} onClick={onClose}>前往账号设置</Link>}
        </div><p className="muted">已有本地视频或 JSON 文件？无需抖音账号即可离线导入。 <Link className="text-button" to="/import" onClick={onClose}>本地导入</Link></p></> : listJob && <p className="notice tone-neutral">列表同步正在运行。单链归档会排入同一账号的任务队列。</p>}
        {account && showAccountContext && <label className="field">目标账号
          <AccountSelect accounts={activeAccounts} value={account.id} onChange={setChosenId} label="目标账号" disabled={action.pending} />
        </label>}
        {account && preferredId !== undefined && preferredId !== account.id &&
          <p className="notice tone-neutral">{chosenId === undefined && selectedAccount?.is_archived ? '账号已归档 · 只读。'
            : `${chosenId === undefined ? '当前视角的账号' : '先前选择的账号'}暂不可用。`}已选择「{accountLabel(account)}」。</p>}
        <div className="spread">
          <label htmlFor="ingest-input"><strong>抖音分享口令或作品链接</strong></label>
          <button className="button small" onClick={() => void paste()} type="button" disabled={action.pending}><Clipboard size={14} />粘贴剪贴板</button>
        </div>
        <textarea id="ingest-input" autoFocus ref={input} rows={4} maxLength={16384} value={value} readOnly={action.pending}
          spellCheck={false} placeholder="可直接粘贴整段分享口令，例如包含 https://v.douyin.com/… 的文本"
          onChange={(event) => setValue(event.target.value)} />
        {clipboardHint && <small className="muted">请在输入框内手动粘贴。</small>}
        {/https?:\/\/(?:[\w.-]+\.)?(?:douyin|iesdouyin)\.com(?=[:/\s]|$)/i.test(value)
          && <div className="row tone-text-ok"><Link2 size={15} />已检测到候选链接，提交后由服务端验证。</div>}
        <ErrorNotice error={action.error}>{errorAction && <Link className="button small" to={errorAction} onClick={onClose}>
          {storageError ? '查看存储设置' : '处理账号状态'}
        </Link>}</ErrorNotice>
        <div className="actions wrap"><small className="muted shortcut-hint">Ctrl / ⌘ + Enter 提交</small>
          <button className="button primary" type="submit" disabled={blocked || !!writePause || action.pending || !value.trim()}
            title={writePause?.message}>
            <Plus size={16} />{action.pending ? '正在安全展开链接…' : '开始归档'}</button></div>
        {!blocked && <Link className="text-button fit" to="/import" onClick={onClose}>批量导入本地文件 →</Link>}
      </form>}
  </Dialog>
}

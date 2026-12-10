import { Check, Clipboard, Link2, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { IngestView } from '../api/types'
import { useAction } from '../hooks/useAction'
import { useResource } from '../hooks/useResource'
import { invalidate, onStream } from '../stores/updates'
import { accountLabels, activeJob, errorText, jobLabels, statusTone } from '../utils/labels'
import { refreshAfterJob, useVault } from './Layout/VaultProvider'
import { Dialog, ErrorNotice, Pill, WorkProgress } from './ui'

const steps = ['已入队', '抓取元数据', '下载媒体', '归档完成']
const settings = '/settings?action=import-cookie'

function IngestResult({ result, onClose, again }: { result: IngestView; onClose: () => void; again: () => void }) {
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
  const stage = complete ? 3
    : work.data?.archive_status === 'downloading' || current?.current_stage === 'downloading' || (current?.assets_downloaded ?? 0) > 0 ? 2
      : current?.status === 'running' ? 1 : 0
  const detail = <Link className="button primary" to={`/works/${workId}`} onClick={onClose}>查看作品详情</Link>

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
        {current.error_code ? errorText(current.error_code, current.error_message ?? jobLabels[current.status])
          : current.error_message ?? jobLabels[current.status]}
        {current.error_code && <code>{current.error_code}</code>}
        {['paused_auth', 'paused_verification'].includes(current.status) && <Link className="button small" to={settings} onClick={onClose}>处理账号状态</Link>}
        {current.error_code === 'DISK_SPACE_LOW' && <Link className="button small" to="/settings#download-settings" onClick={onClose}>查看存储设置</Link>}
      </div>}
      {terminal && current.status === 'succeeded' && work.data && <p className="muted">
        {work.data.archive_status === 'metadata_only' ? '任务完成，已保存元数据存根。' : '任务完成，可查看作品与已保存的资产。'}
      </p>}
      <ErrorNotice error={job.error ?? work.error} retry={() => { job.reload(); work.reload() }} />
    </div>}
    <div className="actions wrap">
      {complete ? <><button className="button" onClick={again}><Plus size={15} />继续归档</button>{detail}</>
        : <><button className="button" onClick={onClose}>{terminal ? '关闭' : '后台继续'}</button>
          <Link className="button" to={jobId == null ? '/jobs' : `/jobs?job_id=${jobId}#history`} onClick={onClose}>前往任务台</Link>
          {terminal && detail}</>}
    </div>
  </div>
}

export function IngestModal({ onClose }: { onClose: () => void }) {
  const { account, accounts, listJob, updateJob } = useVault()
  const [value, setValue] = useState('')
  const [result, setResult] = useState<IngestView>()
  const [clipboardHint, setClipboardHint] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const action = useAction()
  const blocked = account?.auth_status !== 'active'
  const errorCode = action.error instanceof ApiError ? action.error.code : undefined
  const errorAction = errorCode === 'DISK_SPACE_LOW' ? '/settings#download-settings' : errorCode?.startsWith('ACCOUNT_') ? settings : undefined
  const submit = () => action.run(async () => {
    if (!account || blocked || !value.trim()) return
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
    {result ? <IngestResult key={result.work_id} result={result} onClose={onClose} again={() => setResult(undefined)} />
      : <form ref={form} className="dialog-body stack" onSubmit={(event) => { event.preventDefault(); void submit() }}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); form.current?.requestSubmit() }
        }}>
        {blocked ? <><div className="notice tone-warn">
          <span>{accounts.loading ? '正在读取账号状态…' : account ? `账号状态 · ${accountLabels[account.auth_status]}` : '请先配置抖音账号并导入 Cookie。'}</span>
          {!accounts.loading && <Link className="button small" to={settings} onClick={onClose}>前往账号设置</Link>}
        </div><p className="muted">已有本地视频或 JSON 文件？无需抖音账号即可离线导入。 <Link className="text-button" to="/import" onClick={onClose}>本地导入</Link></p></> : listJob && <p className="notice tone-neutral">列表同步正在运行。单链归档会排入同一账号的任务队列。</p>}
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
          {errorCode === 'DISK_SPACE_LOW' ? '查看存储设置' : '处理账号状态'}
        </Link>}</ErrorNotice>
        <div className="actions wrap"><small className="muted shortcut-hint">Ctrl / ⌘ + Enter 提交</small>
          <button className="button primary" type="submit" disabled={blocked || action.pending || !value.trim()}>
            <Plus size={16} />{action.pending ? '正在安全展开链接…' : '开始归档'}</button></div>
        {!blocked && <Link className="text-button fit" to="/import" onClick={onClose}>批量导入本地文件 →</Link>}
      </form>}
  </Dialog>
}

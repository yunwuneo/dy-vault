import { FileUp, LockKeyhole } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import type { AccountView, CookieFormat, CredentialsInput } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { accountSettingsLink } from '../../utils/accounts'
import { accountLabels, enumCookieFormats, errorText } from '../../utils/labels'
import { AccountBadge } from '../AccountBadge'
import { Disclosure } from '../Disclosure'
import { CopyButton, Dialog } from '../ui'

const limit = 512 * 1024

function CookieError({ error, close }: { error: unknown; close: () => void }) {
  if (!error) return null
  if (!(error instanceof ApiError)) {
    return <p className="notice tone-danger" role="alert">凭据提交失败，请稍后重试。</p>
  }
  const details = error.details
  const meta = details && typeof details === 'object' && !Array.isArray(details) ? details : undefined
  const format = typeof meta?.format === 'string' && Object.hasOwn(enumCookieFormats, meta.format) ? meta.format : undefined
  const line = typeof meta?.line_number === 'number' && Number.isSafeInteger(meta.line_number) && meta.line_number > 0 ? meta.line_number : undefined
  const code = /^[A-Z][A-Z0-9_]{0,80}$/.test(error.code) ? error.code : 'HTTP_ERROR'
  const existingId = error.status === 409 && code === 'CONFLICT_ACCOUNT_DUPLICATE' ? meta?.existing_account_id : undefined
  const message = error.status === 413 ? '请求体超过 512 KiB。' : code === 'VALIDATION_ERROR'
    ? '无法解析 Cookie 或可选字段无效，请核对格式后重新导入。'
    : errorText(code, '凭据提交失败，请检查账号状态或稍后重试。')
  return <div className="notice tone-danger error-notice">
    <div role="alert">{message}{format && ` · ${enumCookieFormats[format as CookieFormat]}`}{line && ` · 第 ${line} 行`}</div>
    {typeof existingId === 'number' && Number.isSafeInteger(existingId) && existingId > 0 &&
      <Link className="button small" to={accountSettingsLink(existingId)} onClick={close}>查看已有账号</Link>}
    <Disclosure key={code} variant="inline" title="详情" className="error-details" lazy>
      <div className="row wrap"><code>{code}</code><CopyButton value={code} label="复制错误码" iconOnly /></div>
    </Disclosure>
  </div>
}

export function CookieImportDrawer({ account, close, onSaved }: {
  account: AccountView; close: () => void; onSaved: (account: AccountView) => void
}) {
  const [raw, setRaw] = useState('')
  const [format, setFormat] = useState<CookieFormat>('auto')
  const [verify, setVerify] = useState(true)
  const [agent, setAgent] = useState('')
  const [secUid, setSecUid] = useState('')
  const [fileError, setFileError] = useState('')
  const request = useRef<AbortController>(null)
  const selection = useRef(0)
  const action = useAction()
  useEffect(() => () => {
    request.current?.abort()
    selection.current += 1
  }, [])

  const payload: CredentialsInput = { raw, format, user_agent: agent.trim() || undefined, sec_uid: secUid.trim() || undefined, verify_now: verify }
  const byteLength = raw ? new TextEncoder().encode(JSON.stringify(payload)).byteLength : 0
  const exceedsLimit = byteLength > limit

  function clear() {
    selection.current += 1
    setRaw('')
    setFileError('')
  }
  function dismiss() { clear(); close() }
  async function read(file?: File) {
    if (!file || action.pending) return
    const id = ++selection.current
    if (file.size > limit) { setFileError('所选文件超过 512 KiB。'); return }
    try {
      const value = await file.text()
      if (id !== selection.current) return
      setRaw(value)
      setFileError('')
      action.setError(undefined)
    } catch {
      if (id === selection.current) setFileError('无法读取所选文件。')
    }
  }
  function choose(event: ChangeEvent<HTMLInputElement>) {
    void read(event.currentTarget.files?.[0])
    event.currentTarget.value = ''
  }
  function submit() {
    if (!raw.trim() || exceedsLimit || action.pending) return
    void action.run(async () => {
      const controller = new AbortController()
      request.current = controller
      const saving = api.credentials(account.id, payload, controller.signal)
      clear()
      setAgent('')
      setSecUid('')
      try {
        const result = await saving
        if (!controller.signal.aborted) onSaved(result)
      } catch (error) {
        if (!controller.signal.aborted) throw error
      }
    })
  }

  return <Dialog title="导入抖音 Cookie" className="drawer cookie-drawer" onClose={dismiss} dismissible={!action.pending}>
    <form className="dialog-body stack" autoComplete="off" onSubmit={(event) => { event.preventDefault(); submit() }}>
      <div className="target-account-banner"><span>正在为此账号导入</span><AccountBadge account={account} size="md" label /></div>
      <div className="notice tone-ok"><LockKeyhole size={18} /><span>Cookie 在服务端以 AES-256-GCM 加密保存。提交后清空输入，保存的 Cookie 永不回显。</span></div>
      <label className="field">Cookie 格式<select value={format} disabled={action.pending} onChange={(event) => setFormat(event.target.value as CookieFormat)}>
        {Object.entries(enumCookieFormats).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <label className="file-drop" onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
        event.preventDefault()
        void read(event.dataTransfer.files[0])
      }}>
        <FileUp size={22} /><strong>拖放 Cookie 文件或点击选择</strong><small>支持 .txt、.json · 请求体上限 512 KiB</small>
        <input className="sr-only" type="file" aria-label="选择 Cookie 文件" accept=".txt,.json,text/plain,application/json" onChange={choose} disabled={action.pending} />
      </label>
      {fileError && <p className="notice tone-warn" role="alert">{fileError}</p>}
      <div className="spread"><label htmlFor="cookie-raw">粘贴 Cookie</label>
        <button className="button small flat" type="button" onClick={clear} disabled={!raw || action.pending}>清空</button></div>
      <textarea id="cookie-raw" className="mono" rows={7} value={raw} readOnly={action.pending} autoComplete="off"
        autoCorrect="off" autoCapitalize="off" spellCheck={false} onChange={(event) => {
          selection.current += 1
          setRaw(event.target.value)
          setFileError('')
          action.setError(undefined)
        }} />
      {exceedsLimit && <p className="notice tone-warn" role="alert">请求体超过 512 KiB，请缩小导出文件或粘贴内容。</p>}
      <details className="inline-details">
        <summary>可选字段</summary>
        <div className="stack">
          <label className="field">User-Agent<input value={agent} readOnly={action.pending} maxLength={1024}
            onChange={(event) => setAgent(event.target.value)} placeholder="导出 Cookie 的浏览器 User-Agent" /></label>
          <label className="field">sec_uid<input value={secUid} readOnly={action.pending} maxLength={2048}
            onChange={(event) => setSecUid(event.target.value)} placeholder="仅在自动识别失败时需要" /></label>
        </div>
      </details>
      <label className="checkbox"><input type="checkbox" checked={verify} disabled={action.pending}
        onChange={(event) => setVerify(event.target.checked)} />保存后立即探测登录态（推荐）</label>
      <small className="muted">{verify ? '探测通过后可开始同步。' : `账号会保留在「${accountLabels.paused_manual}」，可稍后验证并恢复。`}</small>
      <CookieError error={action.error} close={dismiss} />
      <div className="actions">
        <button className="button" type="button" disabled={action.pending} onClick={dismiss}>关闭</button>
        <button className="button primary" type="submit" disabled={action.pending || !raw.trim() || exceedsLimit}>
          {action.pending ? '正在保存…' : verify ? '保存并探测' : '加密保存'}</button>
      </div>
    </form>
  </Dialog>
}

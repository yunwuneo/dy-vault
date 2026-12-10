import { KeyRound, LogOut } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { ApiKeyView } from '../../api/types'
import { useAction } from '../../hooks/useAction'
import { useResource } from '../../hooks/useResource'
import { useVault } from '../Layout/VaultProvider'
import { CopyButton, Dialog, ErrorNotice, Time } from '../ui'

function CreateKey({ close, refresh }: { close: () => void; refresh: () => void }) {
  const [name, setName] = useState('')
  const [key, setKey] = useState('')
  const [saved, setSaved] = useState(false)
  const request = useRef<AbortController>(null)
  const action = useAction()
  useEffect(() => () => request.current?.abort(), [])
  function finish() {
    setKey('')
    close()
  }
  return <Dialog title={key ? '保存新 API Key' : '创建 API Key'} onClose={finish} dismissible={!key && !action.pending}>
    {key ? <div className="dialog-body stack">
      <p className="notice tone-warn" role="status">此明文密钥仅展示一次。请复制并妥善保存。</p>
      <input className="mono" aria-label="API Key 明文" value={key} readOnly autoComplete="off" spellCheck={false}
        onFocus={(event) => event.currentTarget.select()} />
      <div><CopyButton value={key} label="复制密钥" sensitive /></div>
      <label className="checkbox"><input type="checkbox" checked={saved} onChange={(event) => setSaved(event.target.checked)} />我已安全保存该密钥</label>
      <div className="actions"><button className="button primary" type="button" onClick={finish} disabled={!saved}>完成并关闭</button></div>
    </div> : <form className="dialog-body stack" autoComplete="off" onSubmit={(event) => {
      event.preventDefault()
      if (!name.trim()) return
      void action.run(async () => {
        const controller = new AbortController()
        request.current = controller
        try {
          const issued = await api.createKey(name.trim(), controller.signal)
          if (controller.signal.aborted) return
          setKey(issued.key)
          setName('')
          refresh()
        } catch (error) {
          if (!controller.signal.aborted) throw error
        }
      })
    }}>
      <label className="field">名称<input autoFocus required maxLength={128} placeholder="例如 NAS 备份脚本" value={name} readOnly={action.pending}
        onChange={(event) => setName(event.target.value)} /></label>
      <p className="muted">调用时使用 <code>Authorization: Bearer dyv_&lt;token&gt;</code> 请求头。</p>
      <ErrorNotice error={action.error} />
      <div className="actions"><button className="button" type="button" disabled={action.pending} onClick={finish}>关闭</button>
        <button className="button primary" type="submit" disabled={!name.trim() || action.pending}>{action.pending ? '正在创建…' : '创建密钥'}</button></div>
    </form>}
  </Dialog>
}

export function SecuritySettings() {
  const { logout, notify } = useVault()
  const keys = useResource('api-keys', api.keys, 'api-keys')
  const logoutAction = useAction()
  const revoke = useAction()
  const [creating, setCreating] = useState(false)
  const [revoking, setRevoking] = useState<ApiKeyView>()
  return <section className="panel stack" id="security" aria-labelledby="security-title">
    <div className="panel-heading"><h2 id="security-title">访问安全</h2></div>
    <div className="spread wrap"><p className="muted">已启用管理员口令登录。</p>
      <button type="button" className="button" disabled={logoutAction.pending} onClick={() => void logoutAction.run(logout)}><LogOut size={15} />退出登录</button></div>
    <ErrorNotice error={logoutAction.error} />
    <div className="panel-heading"><h3>API Key</h3>
      <button type="button" className="button primary" onClick={() => setCreating(true)}><KeyRound size={15} />创建 API Key</button></div>
    {keys.loading && <p className="muted" role="status">正在读取密钥列表…</p>}
    <ErrorNotice error={keys.error} retry={keys.reload} />
    {keys.data?.length === 0 && <p className="panel-empty">尚未创建 API Key。</p>}
    {!!keys.data?.length && <div className="table-scroll"><table className="data-table">
      <thead><tr>{['名称', '前缀', '最近使用', '状态', '操作'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{keys.data.map((item) => <tr key={item.id} className={item.revoked_at ? 'revoked-key' : undefined}>
        <td>{item.name}</td><td><code>{item.key_prefix}••••</code></td><td><Time value={item.last_used_at} fallback="尚未使用" /></td>
        <td><span className={`row nowrap tone-${item.revoked_at ? 'neutral' : 'ok'}`}><i className="status-dot" aria-hidden="true" />{item.revoked_at ? '已吊销' : '有效'}</span></td>
        <td>{!item.revoked_at && <button type="button" className="button small" onClick={() => { revoke.setError(undefined); setRevoking(item) }}>吊销</button>}</td>
      </tr>)}</tbody>
    </table></div>}
    {creating && <CreateKey close={() => setCreating(false)} refresh={keys.reload} />}
    {revoking && <Dialog title="吊销 API Key" onClose={() => setRevoking(undefined)} dismissible={!revoke.pending}>
      <div className="dialog-body stack"><p>确认吊销 <strong>{revoking.name}</strong> <code>{revoking.key_prefix}••••</code>？</p>
        <p className="muted">使用此密钥的客户端将立即失去访问权限。此操作不可撤销。</p>
        <ErrorNotice error={revoke.error} /><div className="actions">
          <button type="button" className="button" disabled={revoke.pending} onClick={() => setRevoking(undefined)}>返回</button>
          <button type="button" className="button danger" disabled={revoke.pending} onClick={() => void revoke.run(async () => {
            await api.revokeKey(revoking.id)
            setRevoking(undefined)
            keys.reload()
            notify('API Key 已吊销')
          })}>确认吊销</button></div>
      </div>
    </Dialog>}
  </section>
}

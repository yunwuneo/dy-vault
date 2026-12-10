import { Eye, EyeOff, LogIn } from 'lucide-react'
import { useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import type { AuthView } from '../api/types'
import { Disclosure } from '../components/Disclosure'
import { Brand } from '../components/ui'
import { ThemeControl } from '../components/Layout/Theme'
import { useAction } from '../hooks/useAction'
import { safeRedirect } from '../utils/safety'

export function LoginPage({ onLogin, version }: { onLogin: (auth: AuthView) => void; version?: string }) {
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const action = useAction()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const status = action.error instanceof ApiError ? action.error.status : undefined
  const submit = () => action.run(async () => {
    if (!password) return
    try {
      const loggingIn = api.login(password)
      setPassword('')
      const auth = await loggingIn
      onLogin(auth)
      void navigate(safeRedirect(params.get('redirect')), { replace: true })
    } catch (error) {
      field.current?.focus()
      throw error
    }
  })
  return <main className="login-page">
    <div className="login-theme"><ThemeControl /></div>
    <section className="panel login-card glass-elevated">
      <Brand compact />
      <h1>dy-vault</h1>
      <p className="muted">个人抖音归档库</p>
      <form className="stack" onSubmit={(event) => { event.preventDefault(); void submit() }}>
        <label className="field">管理员口令
          <span className="password-field">
            <input ref={field} type={visible ? 'text' : 'password'} autoComplete="current-password" autoFocus
              value={password} onChange={(event) => setPassword(event.target.value)} required maxLength={4096} readOnly={action.pending} />
            <button className="button icon-button" type="button" aria-label={visible ? '隐藏口令' : '显示口令'}
              onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={16} /> : <Eye size={16} />}</button>
          </span>
        </label>
        {action.error != null && <div className={`notice tone-${status === 429 ? 'warn' : 'danger'}`}>
          <p role="alert">{status === 401 ? '管理员口令错误，请重试。' : status === 429 ? '登录失败次数过多，请稍后再试。'
            : status === 403 ? '同源校验未通过，请核对访问地址与反向代理配置。' : '登录请求失败，请稍后重试。'}</p>
          {status === 403 && <Disclosure title="详情" variant="inline" className="error-details" lazy>
            <p className="break-text">经反向代理访问时，请核对转发协议与 <code>DY_VAULT_TRUSTED_PROXIES</code>。</p>
          </Disclosure>}
        </div>}
        <button className="button primary" disabled={action.pending || !password} type="submit"><LogIn size={16} />{action.pending ? '正在登录…' : '登录'}</button>
      </form>
      <Disclosure variant="inline" title="忘记口令？" className="login-reset" lazy>
        <p className="muted break-text">请在部署配置中更新 <code>DY_VAULT_ADMIN_PASSWORD_HASH</code>，然后重建容器。</p>
      </Disclosure>
    </section>
    {version && <small className="subtle mono">v{version}</small>}
  </main>
}

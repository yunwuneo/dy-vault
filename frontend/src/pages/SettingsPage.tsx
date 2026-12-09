import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api, ApiError } from '../api/client'
import { useAction } from '../hooks/useAction'
import { accountLabels, statusTone } from '../utils/labels'
import { useVault } from '../components/Layout/VaultProvider'
import { AccountSettings, AccountSetup } from '../components/settings/AccountSettings'
import { CookieImportDrawer } from '../components/settings/CookieImportDrawer'
import { SecuritySettings } from '../components/settings/SecuritySettings'
import { DownloadSettings, SyncSettings } from '../components/settings/SettingsForms'
import { ErrorNotice } from '../components/ui'

export function SettingsPage() {
  const { auth, account, accounts, updateAccount, settings, notify } = useVault()
  const [params] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const [manualImport, setManualImport] = useState<number>()
  const importRequested = params.get('action') === 'import-cookie'
  const drawerId = manualImport ?? (importRequested ? account?.id : undefined)
  const action = useAction()
  function close() {
    setManualImport(undefined)
    if (!importRequested) return
    const next = new URLSearchParams(params)
    next.delete('action')
    void navigate({ pathname: location.pathname, search: next.toString(), hash: location.hash }, { replace: true })
  }
  function start() {
    void action.run(async () => {
      try {
        const result = await api.createAccount()
        updateAccount(result)
        setManualImport(result.id)
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) accounts.reload()
        throw error
      }
    })
  }
  return <section className="page settings-page">
    <div className="page-heading"><h1>账号与设置</h1></div>
    <nav className="settings-nav" aria-label="设置分区">
      <Link to="#account">账号与凭据</Link>{account && <Link to="#sync">同步策略</Link>}
      <Link to="#download-settings">下载与限速</Link>{auth.auth_mode === 'password' && <Link to="#security">访问安全</Link>}
    </nav>
    <ErrorNotice error={accounts.error} retry={accounts.reload} />
    {accounts.loading && <p className="muted" role="status">正在读取账号状态…</p>}
    {account ? <AccountSettings account={account} key={`account-${account.id}`} openImport={() => setManualImport(account.id)} />
      : accounts.data && <AccountSetup start={start} pending={action.pending} error={action.error} />}
    {account && <SyncSettings account={account} key={`sync-${account.id}`} />}
    <ErrorNotice error={settings.error} retry={settings.reload} />
    {settings.loading && <p className="muted" role="status">正在读取下载设置…</p>}
    {settings.data && <DownloadSettings settings={settings.data} />}
    {auth.auth_mode === 'password' ? <SecuritySettings /> : <p className="muted">当前访问模式为 <code>local</code>（免登录）。</p>}
    {drawerId && <CookieImportDrawer accountId={drawerId} close={close} onSaved={(result) => {
      updateAccount(result)
      const tone = statusTone(result.auth_status)
      notify(`Cookie 已保存 · ${accountLabels[result.auth_status]}`, tone === 'ok' ? 'ok' : tone === 'danger' ? 'danger' : 'warn')
      close()
    }} />}
  </section>
}

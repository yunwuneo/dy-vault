import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import type { AccountView } from '../api/types'
import { accountLabel, compareAccountStatus, isAccountAlert } from '../utils/accounts'
import { accountLabels, statusTone } from '../utils/labels'
import { positiveId } from '../utils/safety'
import { Disclosure } from '../components/Disclosure'
import { useVault } from '../components/Layout/VaultProvider'
import { CreateAccountDialog } from '../components/settings/AccountDialogs'
import { AccountsSection } from '../components/settings/AccountsSection'
import { CookieImportDrawer } from '../components/settings/CookieImportDrawer'
import { NotificationsSection } from '../components/settings/NotificationsSection'
import { SecuritySettings } from '../components/settings/SecuritySettings'
import { DownloadSettings } from '../components/settings/SettingsForms'
import { StorageSection } from '../components/settings/storage/StorageSection'
import { storageNavStatus, useStorageResultRead } from '../components/settings/storage/storageState'
import { ErrorNotice } from '../components/ui'

export function SettingsPage() {
  const { auth, accounts, allAccounts, accountMap, nonArchivedAccounts, archivedAccounts, updateAccount, settings, storage, notify } = useVault()
  const [params] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const [localCreate, setLocalCreate] = useState(false)
  const [manualImport, setManualImport] = useState<AccountView>()
  const importRequested = params.get('action') === 'import-cookie'
  const newRequested = params.get('action') === 'new-account'
  const targetId = positiveId(params.get('account_id'))
  const explicitTarget = targetId === undefined ? undefined : accountMap.get(targetId)
  const legacyTarget = importRequested && targetId === undefined && nonArchivedAccounts.length === 1 ? nonArchivedAccounts[0] : undefined
  const legacyFocusId = importRequested && targetId === undefined && nonArchivedAccounts.length > 1
    ? [...nonArchivedAccounts].filter(({ auth_status }) => isAccountAlert(auth_status) || auth_status === 'unconfigured')
      .sort(compareAccountStatus)[0]?.id : undefined
  const manualTarget = manualImport ? accountMap.get(manualImport.id) ?? manualImport : undefined
  const target = manualTarget ?? (importRequested ? explicitTarget ?? legacyTarget : undefined)
  const drawerAccount = target?.is_archived ? undefined : target
  const onlyArchived = nonArchivedAccounts.length === 0 && archivedAccounts.length > 0
  const createOpen = localCreate || newRequested || (importRequested && targetId === undefined && accounts.data?.length === 0)
  const focusId = positiveId(params.get('focus_account')) ?? (explicitTarget?.is_archived && importRequested ? explicitTarget.id : undefined) ?? legacyFocusId
  const showArchivedGuidance = importRequested && targetId === undefined && onlyArchived
  const legacyScroll = location.hash === '#sync' || (importRequested && focusId === undefined && !drawerAccount && !createOpen)
  const anchor = legacyScroll ? (showArchivedGuidance ? 'archived-cookie-guidance' : 'account') : location.hash.slice(1)
  const sectionReady = anchor === 'storage' ? storage.data !== undefined || Boolean(storage.error)
    : anchor !== 'download-settings' || Boolean(settings.data)
  const storageResultRead = useStorageResultRead(storage.data?.latest_migration)
  const storageStatus = storageNavStatus(storage.data, storageResultRead)
  useEffect(() => {
    if (sectionReady && anchor && !anchor.startsWith('account-')) document.getElementById(anchor)?.scrollIntoView()
  }, [anchor, location.key, sectionReady])

  function clearAction() {
    if (!importRequested && !newRequested) return
    const next = new URLSearchParams(params)
    next.delete('action')
    if (importRequested) next.delete('account_id')
    void navigate({ pathname: location.pathname, search: next.toString(), hash: location.hash }, { replace: true })
  }
  function closeCreate() {
    setLocalCreate(false)
    clearAction()
  }
  function closeImport() {
    setManualImport(undefined)
    clearAction()
  }

  return <section className="page settings-page">
    <div className="page-heading"><h1>账号与设置</h1></div>
    <nav className="settings-nav glass-pill" aria-label="设置分区">
      <Link to="#account" aria-current={anchor === 'account' ? 'location' : undefined}>账号管理</Link>
      <Link to="#notifications" aria-current={anchor === 'notifications' ? 'location' : undefined}>告警推送</Link>
      <Link to="#storage" aria-current={anchor === 'storage' ? 'location' : undefined}>存储与迁移
        {storageStatus && <><i className={`status-dot storage-nav-dot tone-${storageStatus.tone}${storageStatus.tone === 'progress' ? ' pulse' : ''}`} aria-hidden="true" />
          <span className="sr-only">{storageStatus.label}</span>
        </>}
      </Link>
      <Link to="#download-settings" aria-current={anchor === 'download-settings' ? 'location' : undefined}>同步与下载</Link>
      {auth.auth_mode === 'password' && <Link to="#security" aria-current={anchor === 'security' ? 'location' : undefined}>访问安全</Link>}
    </nav>
    {importRequested && targetId !== undefined && accounts.data && (!explicitTarget || explicitTarget.is_archived) &&
      <div className="notice tone-neutral row wrap">
        <span>{explicitTarget ? `「${accountLabel(explicitTarget)}」已归档，恢复后可导入 Cookie。` : `未找到编号为 #${targetId} 的账号`}</span>
        <Link className="button small" to="/settings#account">查看全部账号</Link>
      </div>}
    {showArchivedGuidance &&
      <div className="notice tone-neutral row wrap" id="archived-cookie-guidance">
        <span>当前所有抖音账号均已归档。请在下方恢复一个账号，或新增账号后导入 Cookie。</span>
        <Link className="button small" to="/settings#account">查看已归档账号</Link>
        <Link className="button small" to="/settings?action=new-account">新增账号</Link>
      </div>}
    <AccountsSection focusId={focusId} focusKey={focusId !== undefined ? location.key : undefined}
      onCreate={() => setLocalCreate(true)} onImport={setManualImport} />
    <NotificationsSection />
    <StorageSection />
    <ErrorNotice error={settings.error} retry={settings.reload} />
    {settings.loading && <p className="muted" role="status">正在读取同步与下载设置…</p>}
    {settings.data && <DownloadSettings settings={settings.data} />}
    {auth.auth_mode === 'password' ? <SecuritySettings /> : <footer className="settings-access">
      <small className="subtle">访问模式：本机免登录</small>
      <Disclosure variant="ghost" title="如何开启口令保护" lazy>
        <p className="muted break-text">在部署配置中设置 <code>DY_VAULT_AUTH_MODE=password</code>，
          配置 <code>DY_VAULT_ADMIN_PASSWORD_HASH</code> 或 <code>DY_VAULT_ADMIN_PASSWORD</code>，然后重建容器。</p>
      </Disclosure>
    </footer>}
    {createOpen && <CreateAccountDialog first={allAccounts.length === 0} close={closeCreate} created={(account, importCookie) => {
      updateAccount(account)
      closeCreate()
      if (importCookie) setManualImport(account)
      notify('账号已创建')
    }} />}
    {drawerAccount && !createOpen && <CookieImportDrawer account={accountMap.get(drawerAccount.id) ?? drawerAccount} key={drawerAccount.id}
      close={closeImport} onSaved={(result) => {
        updateAccount(result)
        const tone = statusTone(result.auth_status)
        notify(`Cookie 已保存 · ${accountLabels[result.auth_status]}`, tone === 'ok' ? 'ok' : tone === 'danger' ? 'danger' : 'warn')
        closeImport()
      }} />}
  </section>
}

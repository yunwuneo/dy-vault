import { useLocation, useNavigate } from 'react-router-dom'
import { useVault } from '../components/Layout/VaultProvider'
import { withAccountParam } from '../utils/accounts'

export function useAccountScope() {
  const { selectedAccountId, selectedAccount, isUnknownAccount, notify } = useVault()
  const { pathname, search, hash } = useLocation()
  const navigate = useNavigate()

  function setAccountScope(id?: number, confirmLeaveImport?: () => boolean) {
    if (/^\/import\/?$/i.test(pathname)) {
      if (confirmLeaveImport && !confirmLeaveImport()) return
      void navigate(withAccountParam('/', id))
      return
    }
    if (pathname.startsWith('/creators/')) {
      void navigate(withAccountParam('/creators', id))
      return
    }
    if (pathname.startsWith('/collections/') || pathname === '/settings' || pathname.startsWith('/works/')) {
      void navigate(withAccountParam(pathname.startsWith('/collections/') ? '/collections' : '/', id))
      return
    }
    const params = new URLSearchParams(search)
    params.delete('page')
    params.delete('work')
    if (pathname === '/') params.delete('creator_id')
    params.delete('job_id')
    params.delete('job_page')
    params.delete('download_page')
    params.delete('event_page')
    if (id !== undefined && pathname === '/' && params.get('source') === 'local_import') {
      params.delete('source')
      if (params.get('sort') === 'source_order') params.delete('sort')
      notify('已切换至该账号的全部作品。', 'neutral')
    }
    const query = params.toString()
    void navigate(withAccountParam(pathname + (query ? `?${query}` : '') + hash, id))
  }

  return { selectedAccountId, selectedAccount, isUnknownAccount, setAccountScope }
}

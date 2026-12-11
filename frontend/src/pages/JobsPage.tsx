import { Fragment, useEffect } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { AccountScopeSelect } from '../components/AccountSelect'
import { useVault } from '../components/Layout/VaultProvider'
import { DownloadQueue, EventsFeed, JobsHistory, TriggerSync } from '../components/jobs/JobPanels'

export function JobsPage() {
  const { selectedAccountId, selectedAccount } = useVault()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const accountScopeReady = selectedAccountId === undefined || selectedAccount !== undefined
  useEffect(() => {
    if (location.hash && accountScopeReady) document.getElementById(location.hash.slice(1))?.scrollIntoView()
  }, [location, accountScopeReady])
  function change(values: Record<string, string | undefined>) {
    void setParams((current) => {
      const next = new URLSearchParams(current)
      for (const [key, value] of Object.entries(values)) {
        if (!value) next.delete(key)
        else next.set(key, value)
      }
      return next
    }, { replace: true })
  }
  return <section className="page jobs-page">
    <div className="page-heading"><h1>同步与任务</h1><AccountScopeSelect /></div>
    {accountScopeReady && <Fragment key={selectedAccountId ?? 'all'}>
      <div className="jobs-grid">
        <TriggerSync key={`${params.get('account_id')}:${params.get('trigger_scope')}:${params.get('creator_id')}`} params={params} />
        <DownloadQueue params={params} change={change} />
      </div>
      <JobsHistory params={params} change={change} />
      <EventsFeed params={params} change={change} />
    </Fragment>}
  </section>
}

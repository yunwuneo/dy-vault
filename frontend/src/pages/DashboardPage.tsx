import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DashboardResponse } from '../api/types'
import { ActivityCard } from '../components/dashboard/ActivityCard'
import { ArchiveStatusCard } from '../components/dashboard/ArchiveStatusCard'
import { ArchiveTrendChart } from '../components/dashboard/ArchiveTrendChart'
import { DashboardHero } from '../components/dashboard/DashboardHero'
import { DistributionCard } from '../components/dashboard/DistributionCard'
import { StorageCard } from '../components/dashboard/StorageCard'
import { useVault } from '../components/Layout/VaultProvider'
import { ErrorNotice } from '../components/ui'
import { useDashboardResource } from '../hooks/useDashboardResource'
import { useStorageCancellationRequested, useStorageMigrationProgress } from '../stores/migrationProgressStore'
import { withAccountParam } from '../utils/accounts'
import { isExternalStorage, migrationPercent } from '../utils/storage'

function DashboardStorageCard({ data }: { data: DashboardResponse }) {
  const { storage, settings } = useVault()
  const status = storage.data
  const active = status?.active_migration
  const live = useStorageMigrationProgress(active?.id)
  const stopping = useStorageCancellationRequested(active)
  const location = status ? {
    path: status.configured_path,
    external: isExternalStorage(status),
    health: status.health,
  } : undefined
  const migration = stopping ? { percent: null, label: '正在停止', stopping }
    : active?.cleanup_status === 'running' ? { percent: null, label: '清理中' }
    : active ? { percent: migrationPercent(active, live) }
      : !status && data.storage.storage_migration_active ? { percent: null } : undefined
  return <StorageCard storage={data.storage} codecs={data.distributions.by_codec} minFreeMb={settings.data?.min_free_disk_mb}
    location={location} migration={migration} />
}

export function DashboardPage() {
  const { selectedAccountId, selectedAccount, accounts } = useVault()
  const [days, setDays] = useState<14 | 30>(14)
  const openIngest = useOutletContext<() => void>()
  const enabled = selectedAccountId === undefined || selectedAccount !== undefined
  const { data, error, loading, reload } = useDashboardResource(selectedAccountId ?? null, days, enabled)
  const scoped = (to: string) => withAccountParam(to, selectedAccountId)

  return <div className="page dashboard-page">
    {!data && <h1 className="dashboard-title">归档总览</h1>}
    <ErrorNotice error={error} retry={reload} />
    {data ? <div className="dashboard-grid">
      <DashboardHero data={data} empty={accounts.data?.length === 0 && data.summary.total_works === 0} scoped={scoped} openIngest={openIngest} />
      <ArchiveStatusCard downloads={data.downloads} status={data.distributions.by_archive_status} scoped={scoped} />
      <ArchiveTrendChart trend={data.trend} days={days} onDaysChange={setDays} loading={loading} />
      <DashboardStorageCard data={data} />
      <DistributionCard sources={data.distributions.by_source} workTypes={data.distributions.by_work_type} accountId={selectedAccountId} scoped={scoped} />
      <ActivityCard jobs={data.recent_jobs} scoped={scoped} />
    </div> : (loading || accounts.loading) && <>
      <p className="muted" role="status">正在加载概览…</p>
      <div className="dashboard-grid" aria-hidden="true">
        <div className="panel dashboard-wide dashboard-loading"><div className="skeleton" /></div>
        <div className="panel dashboard-narrow dashboard-loading"><div className="skeleton" /></div>
      </div>
    </>}
  </div>
}

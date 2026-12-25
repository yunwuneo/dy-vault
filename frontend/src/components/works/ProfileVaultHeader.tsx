import { FolderUp, Link2, Menu, Plus, SlidersHorizontal, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { CollectionView, WorkFilters } from '../../api/types'
import { useResource } from '../../hooks/useResource'
import { accountLabel, withAccountParam } from '../../utils/accounts'
import { formatBytes, formatCompact, formatNumber } from '../../utils/format'
import { archiveLabels, codecLabels, sortLabels, workLabels } from '../../utils/labels'
import { shortPath } from '../../utils/storage'
import { AccountScopeSelect } from '../AccountSelect'
import { CreatorPicker } from '../creators/CreatorPicker'
import { useShellUI } from '../Layout/ShellContext'
import { useVault } from '../Layout/VaultProvider'
import { SyncMenu } from '../SyncMenu'
import { Dialog } from '../ui'
import { unavailable } from './WorkFilters'
import type { FilterChange } from './WorkFilters'

export type VaultTab = 'all' | 'bookmark' | 'like' | 'unavailable'
export const vaultTabs: { id: VaultTab; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'bookmark', label: '收藏' },
  { id: 'like', label: '喜欢' },
  { id: 'unavailable', label: '已失效' },
]

export function ProfileFilterDialog({
  filters,
  change,
  clear,
  dateFrom,
  dateTo,
  needsOrderAccount,
  activeCollectionId,
  creatorDetail = false,
  onClose,
}: {
  filters: WorkFilters
  change: FilterChange
  clear: () => void
  dateFrom?: string
  dateTo?: string
  needsOrderAccount: boolean
  activeCollectionId?: number
  creatorDetail?: boolean
  onClose: () => void
}) {
  const { selectedAccountId, showAccountContext } = useVault()
  const sourceOrderAllowed = !needsOrderAccount && filters.source !== 'local_import'
    && Number(Boolean(activeCollectionId || filters.creator_id)) + Number(Boolean(filters.source && !['all', 'creator'].includes(filters.source))) === 1

  return (
    <Dialog title="筛选与排序" className="filter-dialog" onClose={onClose}>
      <div className="dialog-body stack">
        {!creatorDetail && showAccountContext && (
          <div className="field">
            <span>账号视角</span>
            <AccountScopeSelect />
          </div>
        )}
        <div className="field-grid">
          {!creatorDetail && (
            <label className="field">
              作品来源
              <select
                value={filters.source ?? ''}
                onChange={(e) => {
                  const value = e.target.value || undefined
                  change({
                    source: value,
                    collection: undefined,
                    availability: value === 'all' ? undefined : filters.availability,
                  })
                }}
              >
                <option value="">全部</option>
                <option value="like">喜欢</option>
                <option value="bookmark">默认收藏</option>
                <option value="creator">博主作品</option>
                <option value="manual_url">手动入库</option>
                <option value="local_import">本地导入</option>
              </select>
            </label>
          )}
          <label className="field">
            归档状态
            <select
              value={filters.archive_status ?? ''}
              onChange={(e) => change({ archive_status: e.target.value || undefined })}
            >
              <option value="">全部状态</option>
              {Object.entries(archiveLabels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        </div>
        <div className="field-grid">
          <label className="field">
            作品类型
            <select
              value={filters.work_type ?? ''}
              onChange={(e) => change({ work_type: e.target.value || undefined })}
            >
              <option value="">全部类型</option>
              {Object.entries(workLabels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label className="field">
            视频编码
            <select
              value={filters.codec ?? ''}
              onChange={(e) => change({ codec: e.target.value || undefined })}
            >
              <option value="">全部编码</option>
              {Object.entries(codecLabels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        </div>
        <label className="field">
          排序方式
          <select
            value={filters.sort ?? ''}
            onChange={(e) => change({ sort: e.target.value || undefined })}
          >
            {Object.entries(sortLabels).map(([k, v]) => (
              <option key={k} value={k} disabled={k === 'source_order' && !sourceOrderAllowed}>{v}</option>
            ))}
          </select>
        </label>
        {!creatorDetail && (
          <div className="stack tight">
            <strong>博主筛选</strong>
            <CreatorPicker
              key={selectedAccountId ?? 'all'}
              accountId={selectedAccountId}
              value={filters.creator_id}
              onChange={(val) => change({ creator_id: val ? String(val) : undefined, author_sec_uid: undefined })}
            />
          </div>
        )}
        <div className="field-grid">
          <label className="field">
            发布起日
            <input type="date" value={dateFrom ?? ''} max={dateTo} onChange={(e) => change({ published_from: e.target.value || undefined })} />
          </label>
          <label className="field">
            发布止日
            <input type="date" value={dateTo ?? ''} min={dateFrom} onChange={(e) => change({ published_to: e.target.value || undefined })} />
          </label>
        </div>
        {unavailable(filters.availability) && (
          <label className="field">
            失效原因
            <select
              value={filters.availability ?? 'unavailable'}
              onChange={(e) => change({ availability: e.target.value || undefined })}
            >
              <option value="unavailable">全部失效</option>
              <option value="missing_from_source">列表消失</option>
              <option value="deleted_upstream">上游已删</option>
              <option value="private_upstream">已设私密</option>
              <option value="story_25_filtered">日常过期</option>
              <option value="restricted_upstream">访问受限</option>
              <option value="unknown">状态未知</option>
            </select>
          </label>
        )}
        <label className="checkbox">
          <input
            type="checkbox"
            checked={filters.include_removed_relations !== false}
            onChange={(e) => change({ include_removed_relations: e.target.checked ? undefined : 'false' })}
          />
          包含源站已移除关系
        </label>
        <div className="actions">
          {!creatorDetail && (
            <Link className="button flat" to={withAccountParam('/collections', selectedAccountId)} onClick={onClose}>
              管理收藏夹
            </Link>
          )}
          <button type="button" className="button" onClick={clear}>重置</button>
          <button type="button" className="button cta" onClick={onClose}>完成</button>
        </div>
      </div>
    </Dialog>
  )
}

export function ProfileVaultHeader({
  heading,
  activeTab,
  onTabSelect,
  collections,
  activeCollectionId,
  onSelectCollection,
  filters,
  change,
  clear,
  dateFrom,
  dateTo,
  needsOrderAccount,
}: {
  heading?: string
  activeTab: VaultTab
  onTabSelect: (tab: VaultTab) => void
  collections: CollectionView[]
  activeCollectionId?: number
  onSelectCollection: (id?: number) => void
  filters: WorkFilters
  change: FilterChange
  clear: () => void
  dateFrom?: string
  dateTo?: string
  needsOrderAccount: boolean
}) {
  const { stats, storage, selectedAccount, nonArchivedAccounts } = useVault()
  const { openDrawer, openIngest } = useShellUI()
  const [filterOpen, setFilterOpen] = useState(false)
  const addMenuRef = useRef<HTMLDetailsElement>(null)

  const name = selectedAccount ? accountLabel(selectedAccount) : '我的归档库'
  const initial = Array.from(name.trim())[0] ?? '库'
  const totalWorks = stats.data?.total_works ?? 0
  const archivedWorks = stats.data?.archived_works ?? 0
  const unavailableWorks = stats.data?.unavailable_works ?? 0
  const totalSize = stats.data?.total_size_bytes
  const libraryPath = storage.data?.configured_path
  const libraryFree = storage.data ? storage.data.library_disk.free_bytes : stats.data?.library_free_bytes
  const failedCount = stats.data?.by_archive_status?.failed ?? 0
  const activeCount = (['pending', 'downloading', 'partial'] as const).reduce((sum, s) => sum + (stats.data?.by_archive_status?.[s] ?? 0), 0)

  const hasAdvancedFilters = Boolean(
    filters.q || filters.archive_status || filters.work_type || filters.codec || filters.creator_id
    || filters.author_sec_uid || dateFrom || dateTo || filters.include_removed_relations === false
    || filters.source === 'local_import' || filters.source === 'manual_url' || filters.source === 'creator'
  )

  const chosenCreator = useResource(filters.creator_id ? String(filters.creator_id) : null,
    (signal) => api.creator(filters.creator_id!, signal), 'creators')

  const chips = [
    ['source', filters.source === 'local_import' ? '本地导入'
      : filters.source === 'manual_url' ? '手动入库'
        : filters.source === 'creator' ? '博主作品' : null],
    ['q', filters.q ? `搜索 · ${filters.q}` : null],
    ['work_type', filters.work_type && filters.work_type !== 'all' ? workLabels[filters.work_type] : null],
    ['codec', filters.codec && filters.codec !== 'all' ? codecLabels[filters.codec] : null],
    ['archive_status', filters.archive_status && filters.archive_status !== 'all' ? archiveLabels[filters.archive_status] : null],
    ['creator_id', filters.creator_id ? `博主 · ${chosenCreator.data?.nickname ?? '已选'}` : null],
    ['author_sec_uid', filters.author_sec_uid ? '已选作者' : null],
    ['published_from', dateFrom ? `起 ${dateFrom}` : null],
    ['published_to', dateTo ? `止 ${dateTo}` : null],
    ['include_removed_relations', filters.include_removed_relations === false ? '仅源站存在' : null],
  ].filter((entry): entry is [string, string] => Boolean(entry[1]))

  const canSync = nonArchivedAccounts.length > 0 && !selectedAccount?.is_archived

  return (
    <>
      {/* Mobile-only minimal top bar */}
      <div className="profile-topbar">
        <span className="profile-topbar-title">{name}</span>
        <div className="profile-topbar-actions">
          <details ref={addMenuRef} className="popover">
            <summary className="button icon-button flat" aria-label="添加作品" title="添加作品">
              <Plus size={21} />
            </summary>
            <div className="popover-panel stack tight">
              <button
                type="button"
                className="button flat small"
                onClick={() => { if (addMenuRef.current) addMenuRef.current.open = false; openIngest() }}
              >
                <Link2 size={15} />单链归档
              </button>
              <Link
                className="button flat small"
                to="/import"
                onClick={() => { if (addMenuRef.current) addMenuRef.current.open = false }}
              >
                <FolderUp size={15} />本地导入
              </Link>
            </div>
          </details>
          <button type="button" className="button icon-button flat" aria-label="打开工作台菜单" onClick={openDrawer}>
            <Menu size={21} />
          </button>
        </div>
      </div>

      {/* Strictly 3-layer minimalist profile header */}
      <header className="profile-header">
        {/* Layer 1: Avatar + name */}
        <div className="profile-row-1">
          <div className="profile-avatar" aria-hidden="true">{initial}</div>
          <div className="profile-name-block">
            <h1 id={heading}>{name}</h1>
            <p className="profile-sub tabular-nums">
              {selectedAccount?.uid ? `ID ${selectedAccount.uid}`
                : libraryPath ? `${shortPath(libraryPath, 24)} · 剩余 ${formatBytes(libraryFree)}`
                  : `个人归档 · ${formatNumber(nonArchivedAccounts.length)} 个账号`}
            </p>
          </div>
        </div>

        {/* Layer 2: Short optional summary */}
        {(libraryPath || failedCount > 0 || activeCount > 0) && (
          <p className="profile-bio clamped tabular-nums">
            {[
              selectedAccount && libraryPath && `${shortPath(libraryPath, 24)} 剩余 ${formatBytes(libraryFree)}`,
              activeCount > 0 && `${formatNumber(activeCount)} 项处理中`,
              failedCount > 0 && `${formatNumber(failedCount)} 项失败`,
            ].filter(Boolean).join(' · ') || '本地媒体与快照已持久归档'}
          </p>
        )}

        {/* Layer 3: Single row of tabular-nums metrics */}
        <div className="profile-stats">
          <span className="profile-stat">
            <strong title={formatNumber(totalWorks)}>{formatCompact(totalWorks)}</strong>作品
          </span>
          <span className="profile-stat">
            <strong title={formatNumber(archivedWorks)}>{formatCompact(archivedWorks)}</strong>已归档
          </span>
          {totalSize != null && (
            <span className="profile-stat">
              <strong>{formatBytes(totalSize)}</strong>存储
            </span>
          )}
          {unavailableWorks > 0 && (
            <button type="button" className="profile-stat-btn" onClick={() => onTabSelect('unavailable')}>
              <strong>{formatCompact(unavailableWorks)}</strong>已留存
            </button>
          )}
        </div>

        {/* Full-width subtle sync CTA button below metrics */}
        {canSync && (
          <div className="profile-sync-row">
            <SyncMenu quick quickLabel="立即同步" />
          </div>
        )}
      </header>

      {/* Sticky minimalist tab bar */}
      <div className="profile-tabs-bar">
        <div className="profile-tabs-list" role="tablist" aria-label="作品分类">
          {vaultTabs.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              role="tab"
              className="profile-tab"
              aria-selected={activeTab === id}
              onClick={() => onTabSelect(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="profile-tabs-filter-btn"
          data-active={hasAdvancedFilters ? 'true' : undefined}
          aria-label="筛选与排序"
          aria-haspopup="dialog"
          onClick={() => setFilterOpen(true)}
        >
          <SlidersHorizontal size={18} />
        </button>
      </div>

      {/* Horizontal collection capsule strip under "收藏" tab (only when custom collections exist) */}
      {activeTab === 'bookmark' && collections.length > 0 && (
        <div className="collection-strip" role="group" aria-label="收藏夹筛选">
          <button
            type="button"
            className="collection-pill"
            aria-pressed={activeCollectionId === undefined}
            onClick={() => onSelectCollection(undefined)}
          >
            默认收藏
          </button>
          {collections.map((col) => (
            <button
              key={col.id}
              type="button"
              className="collection-pill"
              aria-pressed={activeCollectionId === col.id}
              onClick={() => onSelectCollection(col.id)}
            >
              <span>{col.name}</span>
              <small style={{ opacity: 0.7 }}>{formatNumber(col.archived_works)}</small>
            </button>
          ))}
        </div>
      )}

      {/* Active filter chips */}
      {chips.length > 0 && (
        <div className="active-filter-strip">
          {chips.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className="button small chip"
              onClick={() => change({ [key]: undefined })}
            >
              {label}<X size={12} />
            </button>
          ))}
          <button type="button" className="button flat small" onClick={clear}>重置</button>
        </div>
      )}

      {filterOpen && (
        <ProfileFilterDialog
          filters={filters}
          change={change}
          clear={clear}
          dateFrom={dateFrom}
          dateTo={dateTo}
          needsOrderAccount={needsOrderAccount}
          activeCollectionId={activeCollectionId}
          onClose={() => setFilterOpen(false)}
        />
      )}
    </>
  )
}

import { Archive, Download, ExternalLink, Heart, Music2, RefreshCw, ShieldCheck, Star } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { CreatorChip } from '../creators/CreatorChip'
import { Link } from 'react-router-dom'
import type { AssetView, WorkDetail } from '../../api/types'
import { useAssetProgress } from '../../stores/downloadProgressStore'
import { formatBitrate, formatCompact, formatDuration, formatNumber, formatTime } from '../../utils/format'
import { archiveLabels, assetLabels, assetStatusLabels, formatCodecLabel, availabilityLabels, sourceLabels, workLabels } from '../../utils/labels'
import { mediaUrl, trustedShareUrl } from '../../utils/safety'
import { withAccountParam } from '../../utils/accounts'
import { interactionSyncLabels, resolveInteractionState } from '../../utils/interactions'
import { AccountBadge } from '../AccountBadge'
import { Disclosure } from '../Disclosure'
import { DownloadRetryMeta, getDownloadVisualState } from '../DownloadRetryMeta'
import { useVault } from '../Layout/VaultProvider'
import { Avatar, Bytes, CopyValue, ErrorNotice, ProgressBar, Time } from '../ui'

const snapshotLabels = { initial: '首次归档', metadata_changed: '元数据变更', availability_changed: '可用状态变更', tombstone: '失效存根' }
const protectionLabels = {
  missing_from_source: '已从源列表消失', deleted_upstream: '上游作品已删除', private_upstream: '作者已设为私密',
  story_25_filtered: '日常作品已过期受限', restricted_upstream: '上游访问受限', unknown: '上游状态未知', active: '可访问',
}

export function ExternalWorkLink({ value }: { value: string | null }) {
  const url = trustedShareUrl(value)
  return url && <a className="button small icon-button" href={url} target="_blank" rel="noopener noreferrer"
    title="在抖音打开原作品" aria-label="在抖音打开原作品"><ExternalLink size={15} /></a>
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="facts">{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
}

function optionalAsset(asset: AssetView, work: WorkDetail) {
  return ['cover_thumb', 'author_avatar'].includes(asset.role) || (asset.role === 'audio_bgm' && work.work_type === 'video')
}

function Sources({ work }: { work: WorkDetail }) {
  const { accountMap, showAccountContext } = useVault()
  const contextual = showAccountContext || work.accounts.some(({ archived_at }) => archived_at) || work.accounts.length > 1
  const [expanded, setExpanded] = useState(false)
  function prefix(row: WorkDetail['relations'][number] | WorkDetail['collections'][number] | WorkDetail['creators'][number]) {
    if (!contextual || row.account_id === null) return null
    const account = accountMap.get(row.account_id) ?? {
      id: row.account_id, label: row.account_label, nickname: row.account_nickname, archived_at: row.account_archived_at,
    }
    return <><AccountBadge account={account} label /><span aria-hidden="true"> · </span></>
  }
  const entries = [
    ...(work.creators ?? []).map((item) => <span className="row wrap" key={`creator:${item.id}`}>
      {prefix(item)}<CreatorChip id={item.creator_id} name={item.nickname} local={item.is_local} />
    </span>),
    ...work.relations.map((rel) => rel.source_type === 'local_import'
      ? <Link className="text-button" to="/?source=local_import" key={`relation:${rel.id}`}>{sourceLabels.local_import}</Link>
      : <span key={`relation:${rel.id}`} title={rel.removed_at ? `移出时间 ${rel.removed_at}` : undefined}>
        {prefix(rel)}{sourceLabels[rel.source_type]}{rel.state !== 'present' && ' · 已移出'}
      </span>),
    ...work.collections.map((item) => <Link key={`collection:${item.id}`} className="text-button" to={`/collections/${item.collection_id}`}>
      {prefix(item)}{item.name}{(item.state !== 'present' || item.collection_state !== 'present') && ' · 只读快照'}</Link>),
  ]
  return <section className="stack tight"><h3>所属来源、收藏夹与博主</h3>
    {entries.length ? <div className="row wrap inspector-links">
      {expanded ? entries : entries.slice(0, 6)}
      {entries.length > 6 && <button type="button" className="text-button" aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}>{expanded ? '收起' : `+ 展开其余 ${entries.length - 6} 项`}</button>}
    </div> : <p className="muted">暂无来源记录。</p>}
  </section>
}

type RetryProps = { retry: () => void; retryDisabled: boolean; retrySelector?: ReactNode }

export function Overview({
  work,
  retry,
  retryDisabled,
  retrySelector,
  error,
  openImportRaw,
  interactionPending = false,
  onToggleLike,
  onToggleBookmark,
  onSyncInteraction,
}: RetryProps & {
  work: WorkDetail
  error: unknown
  openImportRaw: () => void
  interactionPending?: boolean
  onToggleLike?: () => void
  onToggleBookmark?: () => void
  onSyncInteraction?: () => void
}) {
  const { selectedAccountId, selectedAccount, activeAccounts, settings } = useVault()
  const [signatureExpanded, setSignatureExpanded] = useState(false)
  const [tagsExpanded, setTagsExpanded] = useState(false)
  const interaction = resolveInteractionState(work, work, selectedAccountId)
  const canSyncUpstream = !work.is_local_id && !selectedAccount?.is_archived && activeAccounts.length > 0
  const upstreamInteractionSync = Boolean(settings.data?.interaction_upstream_sync_enabled)
  const syncNote = interaction.likedSyncStatus && interaction.likedSyncStatus !== 'synced'
    ? interactionSyncLabels[interaction.likedSyncStatus]
    : interaction.bookmarkedSyncStatus && interaction.bookmarkedSyncStatus !== 'synced'
      ? interactionSyncLabels[interaction.bookmarkedSyncStatus]
      : (interaction.liked || interaction.bookmarked) ? interactionSyncLabels.synced : null
  const retained = work.availability !== 'active' && ['archived', 'partial'].includes(work.archive_status)
  const stub = work.is_stub || work.archive_status === 'metadata_only'
  const failed = work.media_assets.filter((asset) => asset.status === 'failed')
  const requiredFailed = failed.filter((asset) => !optionalAsset(asset, work)).length
  const pending = work.media_assets.filter((asset) => asset.status === 'pending').length
  const optionalFailed = failed.length - requiredFailed
  const issues = [
    requiredFailed > 0 && `${requiredFailed} 个必需资产失败`,
    optionalFailed > 0 && `${optionalFailed} 个可选资产失败`,
    pending > 0 && `${pending} 个待下载`,
  ].filter(Boolean)
  const tags = tagsExpanded ? work.hashtags : work.hashtags.slice(0, 6)
  const snapshot = work.statistics
  return <div className="stack overview">
    {retained ? <div className="notice protection tone-preserved"><ShieldCheck size={19} /><div>
      <strong>{protectionLabels[work.availability]} · 已留存</strong>
      <p>本地媒体与快照不受影响，可离线查看。</p>
      {work.disappeared_at && <Time value={work.disappeared_at} />}
    </div></div> : stub && <div className="notice protection tone-neutral dashed"><Archive size={19} /><div><strong>仅元数据存根</strong>
      <p>首次发现时作品已无法获取媒体，现保留当时可取得的元数据。</p></div></div>}
    {issues.length > 0 && <div className="notice tone-warn">
      <span>{issues.join(' · ')}</span>
      {!work.is_local_id && <div className="row wrap">{retrySelector}<button type="button" className="button small" onClick={retry} disabled={retryDisabled} title="将本作品全部待下载或失败的资产重新入队">重试归档</button></div>}
    </div>}
    <ErrorNotice error={error} />
    <div className="author-profile">
      <Avatar url={work.author_avatar_url} name={work.author.nickname} large />
      <div className="grow break-text"><strong>{work.author.nickname || '未知作者'}</strong>
        {(work.author.unique_id || work.ip_label) && <div className="muted">
          {[work.author.unique_id && `@${work.author.unique_id}`, work.ip_label].filter(Boolean).join(' · ')}
        </div>}
        {work.author.signature && <button type="button" className="muted signature" aria-expanded={signatureExpanded}
          onClick={() => setSignatureExpanded(!signatureExpanded)}>{work.author.signature}</button>}
      </div>
      {work.creators?.[0] && <Link className="button small" to={`/creators/${work.creators[0].creator_id}`}>博主主页</Link>}
      {work.author.sec_uid && <Link className="button small" to={withAccountParam(`/?${new URLSearchParams({ author_sec_uid: work.author.sec_uid })}`, selectedAccountId)}>查看作者</Link>}
    </div>
    <p className="work-description">{work.desc_text || '无文案作品'}</p>
    {tags.length > 0 && <div className="row wrap inspector-links">{tags.map((tag, index) => {
      const text = tag.replace(/^#/, '')
      return <Link key={`${index}:${tag}`} className="text-button" to={withAccountParam(`/?${new URLSearchParams({ q: text })}`, selectedAccountId)}>#{text}</Link>
    })}{work.hashtags.length > 6 && <button type="button" className="text-button" aria-expanded={tagsExpanded}
      onClick={() => setTagsExpanded(!tagsExpanded)}>{tagsExpanded ? '收起' : `+ 展开其余 ${work.hashtags.length - 6} 个`}</button>}</div>}
    {work.music.title && <p className="music-summary"><Music2 size={15} />{work.music.title}{work.music.author && ` — ${work.music.author}`}</p>}
    {(onToggleLike || onToggleBookmark) && <div className="work-interaction-section stack tight">
      <div className="work-interaction-bar">
        {onToggleLike && <button
          type="button"
          className={`button small work-interaction-btn${interaction.liked ? ' is-liked' : ''}`}
          aria-pressed={interaction.liked}
          disabled={interactionPending || Boolean(selectedAccount?.is_archived)}
          onClick={onToggleLike}
        >
          <Heart size={15} fill={interaction.liked ? 'currentColor' : 'none'} />
          <span>{interaction.liked ? '已点赞' : '点赞'}</span>
        </button>}
        {onToggleBookmark && <button
          type="button"
          className={`button small work-interaction-btn${interaction.bookmarked ? ' is-bookmarked' : ''}`}
          aria-pressed={interaction.bookmarked}
          disabled={interactionPending || Boolean(selectedAccount?.is_archived)}
          onClick={onToggleBookmark}
        >
          <Star size={15} fill={interaction.bookmarked ? 'currentColor' : 'none'} />
          <span>{interaction.bookmarked ? '已收藏' : '收藏'}</span>
        </button>}
        {onSyncInteraction && canSyncUpstream && <button
          type="button"
          className="button small subtle icon-button"
          disabled={interactionPending}
          onClick={onSyncInteraction}
          title={upstreamInteractionSync ? '检测原视频并双向同步抖音点赞/收藏状态' : '从抖音拉取当前点赞/收藏状态（写回同步已在设置中关闭）'}
          aria-label="同步抖音点赞与收藏状态"
        >
          <RefreshCw size={14} className={interactionPending ? 'spin' : undefined} />
        </button>}
      </div>
      {syncNote && <small className="muted">{syncNote}</small>}
    </div>}
    <div className="interactions glass-pill" title={`最近有效抓取 · ${formatTime(work.last_seen_at, 'full')}`}>{([['点赞', snapshot.digg], ['评论', snapshot.comment], ['收藏', snapshot.collect], ['分享', snapshot.share]] as const)
        .map(([name, value]) => <div key={name}><strong title={formatNumber(value)}>{formatCompact(value)}</strong><small>{name}</small></div>)}
    </div>
    <Sources work={work} />
    {work.has_import_source && <button type="button" className="text-button fit" onClick={openImportRaw}>查看导入原始元数据 →</button>}
    {work.share_url && !trustedShareUrl(work.share_url) && <p className="muted break-text">{work.share_url}</p>}
    <section className="stack tight"><h3>归档时间</h3>
      <Facts rows={[
        ['发布', <Time value={work.published_at} />], ['归档', <Time value={work.archived_at} />],
        ...(work.disappeared_at ? [['失效', <Time value={work.disappeared_at} />] as [string, ReactNode]] : []),
      ]} />
    </section>
    <Disclosure variant="subtle" title="归档记录与变更历史" meta={`${work.snapshots.length} 条快照`} lazy>
      <div className="stack">
        <Facts rows={[['首次发现', <Time value={work.first_seen_at} />], ['最近确认', <Time value={work.last_seen_at} />]]} />
        {work.snapshots.length > 0 && <ol className="timeline">{work.snapshots.map((item) => <li key={item.id}>
          <div><strong>{snapshotLabels[item.reason]}</strong> <span className="muted">· {availabilityLabels[item.availability]}</span></div>
          <Time value={item.captured_at} />
          {item.reason === 'metadata_changed' && <Disclosure title="查看快照文案" variant="ghost" lazy>
            <p className="work-description">{item.author_nickname && <strong>{item.author_nickname}<br /></strong>}{item.desc_text || '无文案'}</p>
          </Disclosure>}
        </li>)}</ol>}
      </div>
    </Disclosure>
  </div>
}

function AssetProgress({ id }: { id: number }) {
  const progress = useAssetProgress(id)
  return <ProgressBar value={progress?.bytes_total ? progress.bytes_downloaded / progress.bytes_total : null} />
}

export function Technical({ work, retry, retryDisabled, retrySelector }: RetryProps & { work: WorkDetail }) {
  const roleOrder = Object.keys(assetLabels)
  const assets = [...work.media_assets].sort((a, b) => roleOrder.indexOf(a.role) - roleOrder.indexOf(b.role) || a.sort_order - b.sort_order)
  return <div className="stack">
    <Facts rows={[
      ['作品 ID', <span className="row wrap"><CopyValue value={work.aweme_id} label="复制作品 ID" />{work.is_local_id && <small className="subtle">（本地生成）</small>}</span>],
      ['类型', workLabels[work.work_type]],
      ['画质', [
        work.primary_width && work.primary_height && `${work.primary_width}×${work.primary_height}`,
        work.primary_fps != null && `${work.primary_fps} fps`,
        formatCodecLabel(work.primary_codec, work.is_h265),
      ].filter(Boolean).join(' · ') || '—'],
      ['时长', formatDuration(work.duration_ms) || '—'],
      ['总大小', <Bytes value={work.total_size_bytes} />],
    ]} />
    <div className="spread wrap"><h3>资产清单</h3>
      {!work.is_local_id && assets.some(({ status }) => status === 'failed') && retrySelector}
    </div>
    {!assets.length && <p className="muted">该作品没有媒体资产。</p>}
    {assets.map((asset) => {
      const url = mediaUrl(asset.download_url)
      const parameters = [asset.mime_type, asset.width && asset.height && `${asset.width}×${asset.height}`,
        formatCodecLabel(asset.video_codec, asset.is_h265), asset.audio_codec?.toUpperCase(), asset.bitrate && formatBitrate(asset.bitrate),
        asset.fps && `${asset.fps} fps`, asset.gear_name].filter(Boolean)
      const state = getDownloadVisualState(asset)
      const showStatus = asset.status === 'downloading' || asset.status === 'failed' || state === 'scheduled'
        || (asset.status === 'pending' && state !== 'pending')
      return <article className="asset-card stack tight" key={asset.id}>
        <div className="spread"><div className="row wrap"><strong>{assetLabels[asset.role]} {asset.sort_order > 0 && `#${String(asset.sort_order).padStart(3, '0')}`}</strong>
          {asset.file_size_bytes != null && <small className="subtle"><Bytes value={asset.file_size_bytes} /></small>}
          {showStatus && <DownloadRetryMeta item={asset} workId={work.id} />}
        </div>{url && asset.status === 'ready' && <a className="button small icon-button" href={url} download
          title="下载原文件" aria-label={`下载${assetLabels[asset.role]}`}><Download size={15} /></a>}</div>
        {asset.status === 'downloading' && <AssetProgress id={asset.id} />}
        {(parameters.length > 0 || asset.rel_path || asset.sha256 || asset.last_error || asset.error_code || asset.status !== 'ready') &&
          <Disclosure variant="ghost" title="校验与参数" lazy>
            <div className="stack tight">
              {(asset.status === 'pending' || asset.status === 'unavailable') && !showStatus &&
                <p className="muted">{assetStatusLabels[asset.status]}</p>}
              {optionalAsset(asset, work) && <p className="muted">可选资产</p>}
              {parameters.length > 0 && <p className="mono muted break-text">{parameters.join(' · ')}</p>}
              {asset.rel_path && <CopyValue value={asset.rel_path} label="复制资产路径" />}
              {asset.sha256 && <div className="row wrap"><span className="muted">SHA-256</span><CopyValue value={asset.sha256} hash label="复制 SHA-256" /></div>}
              {asset.error_code && <code>{asset.error_code}</code>}
              {asset.last_error && <p className="text-danger break-text">{asset.last_error}</p>}
            </div>
          </Disclosure>}
        {asset.status === 'failed' && !work.is_local_id && <button type="button" className="button small fit" onClick={retry} disabled={retryDisabled}
          title="重试此作品的全部待下载与失败资产">立即重试</button>}
      </article>
    })}
    <Disclosure variant="subtle" title="高级标识与存储路径" lazy>
      <Facts rows={[
        ['归档状态', archiveLabels[work.archive_status]], ['可用状态', availabilityLabels[work.availability]],
        ['上游原因', work.upstream_reason], ['存根', work.is_stub ? '是' : '否'], ['主码率', formatBitrate(work.primary_bitrate)],
        ['归档目录', <CopyValue value={work.storage_rel_dir} label="复制归档目录" />],
      ]} />
    </Disclosure>
  </div>
}

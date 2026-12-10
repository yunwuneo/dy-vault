import { Archive, Download, ExternalLink, FolderUp, Music2, ShieldCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { AssetView, WorkDetail } from '../../api/types'
import { useAssetProgress } from '../../stores/downloadProgressStore'
import { formatBitrate, formatBytes, formatCompact, formatDuration, formatNumber } from '../../utils/format'
import { archiveLabels, assetLabels, formatCodecLabel, availabilityLabels, sourceLabels, statusTone, workLabels } from '../../utils/labels'
import { mediaUrl, trustedShareUrl } from '../../utils/safety'
import { withAccountParam } from '../../utils/accounts'
import { AccountBadge } from '../AccountBadge'
import { DownloadRetryMeta } from '../DownloadRetryMeta'
import { useVault } from '../Layout/VaultProvider'
import { Avatar, Bytes, CopyValue, ErrorNotice, Pill, ProgressBar, Time } from '../ui'

const snapshotLabels = { initial: '首次归档', metadata_changed: '元数据变更', availability_changed: '可用状态变更', tombstone: '失效存根' }
const protectionLabels = {
  missing_from_source: '已从源列表消失', deleted_upstream: '上游作品已删除', private_upstream: '作者已设为私密',
  story_25_filtered: '日常作品已过期受限', restricted_upstream: '上游访问受限', unknown: '上游状态未知', active: '可访问',
}

export function ExternalWorkLink({ value, iconOnly = false }: { value: string | null; iconOnly?: boolean }) {
  const url = trustedShareUrl(value)
  return url ? <a className={`button small ${iconOnly ? 'icon-button' : ''}`} href={url} target="_blank" rel="noopener noreferrer"
    title="在抖音打开原作品" aria-label="在抖音打开原作品"><ExternalLink size={15} />{!iconOnly && '在抖音打开原作品'}</a>
    : value && !iconOnly ? <span className="muted break-text">{value}</span> : null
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
  const groups = new Map<number | null, ReactNode[]>()
  const count = work.relations.length + work.collections.length
  function add(row: WorkDetail['relations'][number] | WorkDetail['collections'][number], content: ReactNode) {
    const id = contextual && count > 8 ? row.account_id : null
    const chips = groups.get(id) ?? []
    chips.push(content)
    groups.set(id, chips)
  }
  function prefix(row: WorkDetail['relations'][number] | WorkDetail['collections'][number]) {
    if (!contextual || row.account_id === null) return null
    const account = accountMap.get(row.account_id) ?? {
      id: row.account_id, label: row.account_label, nickname: row.account_nickname, archived_at: row.account_archived_at,
    }
    return <><AccountBadge account={account} label /><span aria-hidden="true"> · </span></>
  }
  for (const rel of work.relations) {
    add(rel, rel.source_type === 'local_import'
      ? <Link className="pill" to="/?source=local_import" key={`relation:${rel.id}`}><FolderUp size={14} />{sourceLabels.local_import}</Link>
      : <span className={`pill ${rel.state !== 'present' ? 'dashed' : ''}`} key={`relation:${rel.id}`}
        title={rel.removed_at ? `移出时间 ${rel.removed_at}` : undefined}>
        {prefix(rel)}{sourceLabels[rel.source_type]}{rel.state !== 'present' && ' · 已移出'}
      </span>)
  }
  for (const item of work.collections) {
    const removed = item.state !== 'present' || item.collection_state !== 'present'
    add(item, <Link key={`collection:${item.id}`} className={`pill ${removed ? 'dashed' : ''}`}
      to={`/collections/${item.collection_id}`}>{prefix(item)}{item.name}{removed && ' · 只读快照'}</Link>)
  }
  return <section className="stack tight"><h3>所属来源与收藏夹</h3>
    {count ? Array.from(groups, ([id, chips]) => <div className="row wrap" key={id ?? 'all'}>{chips}</div>)
      : <p className="muted">暂无来源记录。</p>}
  </section>
}

type RetryProps = { retry: () => void; retryDisabled: boolean; retrySelector?: ReactNode }

export function Overview({ work, retry, retryDisabled, retrySelector, error, openImportRaw }: RetryProps & {
  work: WorkDetail; error: unknown; openImportRaw: () => void
}) {
  const { selectedAccountId } = useVault()
  const retained = work.availability !== 'active' && ['archived', 'partial'].includes(work.archive_status)
  const stub = work.is_stub || work.archive_status === 'metadata_only'
  const failed = work.media_assets.filter((asset) => asset.status === 'failed')
  const requiredFailed = failed.filter((asset) => !optionalAsset(asset, work)).length
  const pending = work.media_assets.filter((asset) => asset.status === 'pending').length
  const actionable = failed.length + pending > 0
  const snapshot = work.statistics
  return <div className="stack overview">
    {retained ? <div className="notice protection tone-preserved"><ShieldCheck size={19} /><div>
      <strong>{protectionLabels[work.availability]} · 本地已留存</strong>
      <p>已落盘媒体与有效原始快照继续保留，可随时离线查看和下载。</p>
      {work.disappeared_at && <Time value={work.disappeared_at} />}{work.upstream_reason && <code> · {work.upstream_reason}</code>}
    </div></div> : stub && <div className="notice protection tone-neutral dashed"><Archive size={19} /><div><strong>仅元数据存根</strong>
      <p>首次发现时作品已无法获取媒体，现保留当时可取得的元数据。</p></div></div>}
    {work.is_local_id && <p className="notice tone-neutral"><FolderUp size={17} /><span>此作品使用离线生成的本地编号。</span></p>}
    {actionable && <div className="notice tone-warn">
      <span>{requiredFailed} 个必需资产失败 · {failed.length - requiredFailed} 个可选资产失败 · {pending} 个待下载</span>
      {!work.is_local_id && <div className="row wrap">{retrySelector}<button type="button" className="button small" onClick={retry} disabled={retryDisabled} title="将本作品全部待下载或失败的资产重新入队">重试归档</button></div>}
    </div>}
    <ErrorNotice error={error} />
    <div className="author-profile">
      <Avatar url={work.author_avatar_url} name={work.author.nickname} large />
      <div className="grow break-text"><strong>{work.author.nickname || '未知作者'}</strong>
        {(work.author.unique_id || work.ip_label) && <div className="muted">{work.author.unique_id && `@${work.author.unique_id}`}{work.ip_label && ` · ${work.ip_label}`}</div>}
        {work.author.signature && <p className="muted signature" title={work.author.signature}>{work.author.signature}</p>}
      </div>
      {work.author.sec_uid && <Link className="button small" to={withAccountParam(`/?${new URLSearchParams({ author_sec_uid: work.author.sec_uid })}`, selectedAccountId)}>筛选该作者</Link>}
    </div>
    <p className="work-description">{work.desc_text || '无文案作品'}</p>
    {work.hashtags.length > 0 && <div className="row wrap">{work.hashtags.map((tag, index) => {
      const text = tag.replace(/^#/, '')
      return <Link key={`${index}:${tag}`} className="pill" to={withAccountParam(`/?${new URLSearchParams({ q: text })}`, selectedAccountId)}>#{text}</Link>
    })}</div>}
    {work.music.title && <p className="music-summary"><Music2 size={15} />{work.music.title}{work.music.author && ` — ${work.music.author}`}</p>}
    <section><h3>互动快照</h3>
      <div className="interactions">{([['点赞', snapshot.digg], ['评论', snapshot.comment], ['收藏', snapshot.collect], ['分享', snapshot.share]] as const)
        .map(([name, value]) => <div key={name}><strong title={formatNumber(value)}>{formatCompact(value)}</strong><small>{name}</small></div>)}
      </div><small className="muted">最近有效抓取 · <Time value={work.last_seen_at} /></small>
    </section>
    <Sources work={work} />
    {work.has_import_source && <button type="button" className="text-button fit" onClick={openImportRaw}>查看导入原始元数据 →</button>}
    {work.share_url && <div><ExternalWorkLink value={work.share_url} /></div>}
    <section className="stack tight"><h3>归档时间</h3>
      <Facts rows={[
        ['发布时间', <Time value={work.published_at} />], ['首次发现', <Time value={work.first_seen_at} />],
        ['归档完成', <Time value={work.archived_at} />], ['最近确认', <Time value={work.last_seen_at} />],
        ...(work.disappeared_at ? [['首次失效', <Time value={work.disappeared_at} />] as [string, ReactNode]] : []),
      ]} />
    </section>
    {work.snapshots.length > 0 && <section className="stack tight"><h3>变更时间线</h3>
      <ol className="timeline">{work.snapshots.map((item) => <li key={item.id}>
        <div><strong>{snapshotLabels[item.reason]}</strong> <span className="muted">· {availabilityLabels[item.availability]}</span></div>
        <Time value={item.captured_at} />
        {item.reason === 'metadata_changed' && <details><summary>查看快照文案</summary>
          <p className="work-description">{item.author_nickname && <strong>{item.author_nickname}<br /></strong>}{item.desc_text || '无文案'}</p>
        </details>}
      </li>)}</ol>
    </section>}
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
      ['作品 ID', <span className="row wrap"><CopyValue value={work.aweme_id} label="复制作品 ID" />{work.is_local_id && <Pill>本地生成</Pill>}</span>],
      ['作品类型', workLabels[work.work_type]],
      ['归档状态', <Pill tone={statusTone(work.archive_status)}>{archiveLabels[work.archive_status]}</Pill>],
      ['可用状态', availabilityLabels[work.availability]], ['存根', work.is_stub ? '是' : '否'],
      ['主分辨率', work.primary_width && work.primary_height ? `${work.primary_width} × ${work.primary_height}` : '—'],
      ['主编码', formatCodecLabel(work.primary_codec, work.is_h265)],
      ['帧率', work.primary_fps == null ? '—' : `${work.primary_fps} fps`],
      ['码率', formatBitrate(work.primary_bitrate)], ['时长', formatDuration(work.duration_ms) || '—'],
      ['媒体大小', <Bytes value={work.total_size_bytes} />],
      ['归档目录', <CopyValue value={work.storage_rel_dir} label="复制归档目录" />],
    ]} />
    <div className="spread wrap"><h3>资产清单</h3>
      {!work.is_local_id && assets.some(({ status }) => status === 'failed') && retrySelector}
    </div>
    {!assets.length && <p className="muted">该作品没有媒体资产。</p>}
    {assets.map((asset) => {
      const url = mediaUrl(asset.download_url)
      const parameters = [asset.mime_type, asset.width && asset.height && `${asset.width}×${asset.height}`,
        formatCodecLabel(asset.video_codec, asset.is_h265), asset.audio_codec?.toUpperCase(), asset.bitrate && formatBitrate(asset.bitrate),
        asset.fps && `${asset.fps} fps`, asset.gear_name, asset.file_size_bytes != null && formatBytes(asset.file_size_bytes)].filter(Boolean)
      return <article className="asset-card stack tight" key={asset.id}>
        <div className="spread"><div className="row wrap"><strong>{assetLabels[asset.role]} {asset.sort_order > 0 && `#${String(asset.sort_order).padStart(3, '0')}`}</strong>
          <DownloadRetryMeta item={asset} workId={work.id} />
          {optionalAsset(asset, work) && <small className="muted">可选</small>}
        </div>{url && asset.status === 'ready' && <a className="button small icon-button" href={url} download
          title="下载原文件" aria-label={`下载${assetLabels[asset.role]}`}><Download size={15} /></a>}</div>
        {asset.status === 'downloading' && <AssetProgress id={asset.id} />}
        {parameters.length > 0 && <p className="mono muted break-text">{parameters.join(' · ')}</p>}
        {asset.rel_path && <CopyValue value={asset.rel_path} label="复制资产路径" />}
        {asset.sha256 && <div className="row wrap"><span className="muted">SHA-256</span><CopyValue value={asset.sha256} hash label="复制 SHA-256" /></div>}
        {asset.last_error && <p className="text-danger break-text">{asset.last_error}</p>}
        {asset.status === 'failed' && !work.is_local_id && <button type="button" className="button small fit" onClick={retry} disabled={retryDisabled}
          title="重试此作品的全部待下载与失败资产">立即重试</button>}
      </article>
    })}
  </div>
}

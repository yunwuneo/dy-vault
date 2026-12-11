import { ChevronDown, ExternalLink } from 'lucide-react'
import { useId, useState } from 'react'
import type { ImportItemPatch, ImportItemView, JsonObject } from '../../api/types'
import { formatNumber } from '../../utils/format'
import { assetLabels, errorText, importFormatLabels, importIdSourceLabels, importMatchLabels, statusTone, workLabels } from '../../utils/labels'
import { Disclosure } from '../Disclosure'
import { Bytes, ErrorNotice, Pill, Time } from '../ui'
import { CreatorMapPopover } from './ImportCreatorGroups'
import { ImportMessages, ImportWorkIcon } from './ImportBatchPanels'

export interface CandidateDraft {
  aweme_id: string
  desc_text: string
  author_nickname: string
  published_at: string
  hashtags: string
}

const fieldLabels: Record<string, string> = {
  desc_text: '标题 / 描述', author_nickname: '作者昵称', author_sec_uid: '作者安全标识', author_uid: '作者 UID',
  author_unique_id: '作者账号', author_signature: '作者签名', work_type: '作品类型', share_url: '分享链接',
  published_at: '发布时间', published_at_unix: '发布时间', hashtags: '话题标签', hashtags_json: '话题标签', hashtags_text: '话题标签',
  music_title: 'BGM 标题', music_id: 'BGM ID', music_author: 'BGM 作者', ip_label: 'IP 属地', statistics: '互动统计',
  digg_count: '点赞数', comment_count: '评论数', collect_count: '收藏数', share_count: '分享数',
  duration_ms: '视频时长', image_count: '图片数量', live_photo_count: '实况图片数量',
  primary_width: '视频宽度', primary_height: '视频高度', primary_codec: '视频编码', is_h265: '视频编码',
  primary_bitrate: '视频码率', primary_fps: '视频帧率',
}

export const selectableCandidate = ({ match_status, creator_action }: ImportItemView) =>
  creator_action !== 'unassigned' && match_status !== 'conflict' && match_status !== 'error'

function localDate(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 19)
}

function stringList(value: JsonObject[string] | undefined) {
  return Array.isArray(value) ? value.filter((tag): tag is string => typeof tag === 'string') : []
}

export function candidateDraft(item: ImportItemView): CandidateDraft {
  return {
    aweme_id: item.is_local_id ? '' : item.effective_aweme_id ?? '',
    desc_text: item.display_title,
    author_nickname: item.author_nickname,
    published_at: localDate(item.published_at),
    hashtags: stringList(item.overrides?.hashtags ?? item.parsed_metadata.hashtags).join(', '),
  }
}

function CandidateEditor({ item, draft, onDraft, onPatch, disabled, patchError }: {
  item: ImportItemView; draft?: CandidateDraft; onDraft: (draft?: CandidateDraft) => void;
  onPatch: (patch: ImportItemPatch) => void; disabled: boolean; patchError: unknown
}) {
  const initial = candidateDraft(item)
  const current = draft ?? initial
  const tags = current.hashtags.split(/[\s,，]+/u).filter(Boolean)
  const invalidTags = tags.length > 128 || tags.some((tag) => Array.from(tag).length > 128)
  const publishedAt = current.published_at ? new Date(current.published_at) : null
  const validDate = publishedAt === null || !Number.isNaN(publishedAt.getTime())
  const tagErrorId = useId()
  const publishedHintId = useId()
  function field(name: keyof CandidateDraft, value: string) {
    const next = { ...current, [name]: value }
    onDraft(JSON.stringify(next) === JSON.stringify(initial) ? undefined : next)
  }
  return <form className="stack import-candidate-editor" onSubmit={(event) => {
    event.preventDefault()
    if (!draft || invalidTags || !validDate) return
    const overrides: NonNullable<ImportItemPatch['overrides']> = {}
    if (current.aweme_id !== initial.aweme_id) overrides.aweme_id = current.aweme_id || null
    if (current.desc_text !== initial.desc_text) overrides.desc_text = current.desc_text
    if (current.author_nickname !== initial.author_nickname) overrides.author_nickname = current.author_nickname
    if (current.published_at !== initial.published_at) {
      overrides.published_at = publishedAt?.toISOString() ?? null
    }
    if (current.hashtags !== initial.hashtags) overrides.hashtags = tags
    onPatch({ overrides })
  }}>
    <div className="row wrap"><h3>修正元数据</h3>{draft && <small className="text-warn">未保存</small>}</div>
    <label className="field">作品 ID
      <input value={current.aweme_id} onChange={(event) => field('aweme_id', event.target.value)}
        inputMode="numeric" pattern="[0-9]{1,32}" maxLength={32} readOnly={disabled}
        title="请输入 1 至 32 位数字，或留空恢复识别值" />
      <small className="muted">{item.is_local_id && item.effective_aweme_id ? <>本地编号：<code>{item.effective_aweme_id}</code> · </> : null}留空使用识别值。</small>
    </label>
    <label className="field">标题 / 描述
      <textarea rows={3} maxLength={4096} readOnly={disabled} value={current.desc_text} onChange={(event) => field('desc_text', event.target.value)} />
    </label>
    <div className="field-grid">
      <label className="field">作者昵称
        <input value={current.author_nickname} readOnly={disabled} maxLength={256} onChange={(event) => field('author_nickname', event.target.value)} />
      </label>
      <label className="field">发布时间
        <input type="datetime-local" step={1} value={current.published_at} readOnly={disabled} aria-describedby={publishedHintId}
          aria-invalid={!validDate || undefined} onChange={(event) => field('published_at', event.target.value)} />
        <small id={publishedHintId} className={validDate ? 'muted' : 'text-danger'}>
          {validDate ? '留空使用识别值。' : '请输入有效的日期和时间，或留空使用识别值。'}
        </small>
      </label>
    </div>
    <label className="field">话题标签
      <input value={current.hashtags} readOnly={disabled} onChange={(event) => field('hashtags', event.target.value)}
        aria-invalid={invalidTags || undefined} aria-describedby={invalidTags ? tagErrorId : undefined} placeholder="用逗号或空格分隔" />
      {invalidTags && <small id={tagErrorId} className="text-danger">最多 128 个标签，每个标签最多 128 个字符。</small>}
    </label>
    <ErrorNotice error={patchError} />
    <div className="row wrap">
      <button className="button primary small" type="submit" disabled={disabled || !draft || invalidTags || !validDate}>保存修正</button>
      <button className="button small" type="button" disabled={disabled || (!draft && !item.overrides)}
        onClick={() => item.overrides === null ? onDraft() : onPatch({ reset_overrides: true })}>恢复识别值</button>
    </div>
  </form>
}

function CandidateFiles({ item }: { item: ImportItemView }) {
  const diff = item.diff
  const fields = [...new Set(diff.missing_fields.map((name) => Object.hasOwn(fieldLabels, name) ? fieldLabels[name] : '其他元数据'))]
  if (diff.will_write_raw_initial) fields.push('首次原始快照')
  if (diff.will_write_raw_latest) fields.push('最新原始快照')
  if (diff.will_write_import_source) fields.push('导入原始元数据')
  function assets(values: typeof diff.missing_assets) {
    return values.map(({ role, sort_order }) => `${assetLabels[role]}${sort_order ? ` #${sort_order}` : ''}`).join('、')
  }
  const source = item.overrides?.aweme_id ? 'override' : item.id_source
  const files = <ul className="import-file-list">
    {item.files.map((file) => <li key={file.rel_path} className="row wrap">
      <code className="grow break-text">{file.rel_path}</code>
      <small className="subtle">{file.role ? assetLabels[file.role] : '元数据 / 附属文件'}</small>
      <span className="nowrap"><Bytes value={file.file_size_bytes} /></span>
    </li>)}
  </ul>
  return <div className="stack">
    {item.matched_work_id !== null && <section className="stack tight">
      <div className="spread wrap"><h3>匹配对比</h3>
        <a className="text-button row" href={`/works/${item.matched_work_id}`} target="_blank" rel="noopener noreferrer">
          已有作品 {diff.existing_aweme_id ?? `#${item.matched_work_id}`}<ExternalLink size={14} />
        </a>
      </div>
      <dl className="import-diff">
        <div><dt>已有保留</dt><dd>{assets(diff.existing_assets) || '已有元数据与归档记录'}</dd></div>
        <div><dt>本次补全</dt><dd>{[assets(diff.missing_assets), fields.join('、')].filter(Boolean).join(' · ') || '无缺失内容'}</dd></div>
      </dl>
    </section>}
    {item.files.length > 4
      ? <Disclosure variant="subtle" title="配对文件" meta={`${formatNumber(item.files.length)} 个`} lazy>{files}</Disclosure>
      : <section className="stack tight"><h3>配对文件</h3>
        {item.files.length ? files : <p className="muted">没有配对文件。</p>}
      </section>}
    {item.match_reason && item.match_reason !== item.error_code && <p className="muted">{errorText(item.match_reason, '请查看识别信息。')}</p>}
    <Disclosure variant="ghost" title="识别信息" lazy>
      <dl className="facts">
        <div><dt>ID 来源</dt><dd>{source ? importIdSourceLabels[source] ?? source : '未识别'}</dd></div>
        <div><dt>置信度</dt><dd>{item.confidence ?? '—'}</dd></div>
        {item.primary_sha256 && <div><dt>主媒体 SHA-256</dt><dd><code>{item.primary_sha256}</code></dd></div>}
        {item.match_reason && item.match_reason !== item.error_code && <div><dt>匹配原因</dt><dd><code>{item.match_reason}</code></dd></div>}
      </dl>
    </Disclosure>
    <ImportMessages warnings={item.warnings} errorCode={item.error_code} errorMessage={item.error_message} />
  </div>
}

export function ImportCandidate({ item, draft, onDraft, onPatch, disabled, patchError, creatorAccountId }: {
  item: ImportItemView; draft?: CandidateDraft; onDraft: (draft?: CandidateDraft) => void;
  onPatch: (patch: ImportItemPatch) => void; disabled: boolean; patchError: unknown; creatorAccountId?: number
}) {
  const [expanded, setExpanded] = useState(false)
  const canSelect = selectableCandidate(item)
  const unassigned = item.creator_action === 'unassigned'
  const detailsId = useId()
  const rawTitle = item.display_title || item.group_key
  const title = rawTitle === item.effective_aweme_id || /^\d{19}$/.test(rawTitle) ? '无标题作品' : rawTitle
  const toggleSelected = (selected: boolean) => onPatch({ selected })
  return <li className="import-candidate">
    <div className="import-candidate-row" title={unassigned ? '先指定博主' : undefined}>
      <input type="checkbox" checked={item.selected} disabled={!canSelect || disabled} title={unassigned ? '先指定博主' : undefined}
        onChange={(event) => toggleSelected(event.target.checked)}
        aria-label={`选择 ${title}`} />
      <button type="button" className="import-candidate-toggle" aria-expanded={expanded} aria-controls={detailsId}
        onClick={() => setExpanded(!expanded)}>
        <ImportWorkIcon type={item.work_type} />
        <span className="stack tight">
          <strong className="break-text">{title}</strong>
          <small className="subtle truncate">
            {item.author_nickname || '未知作者'} · <Time value={item.published_at} mode="short" />
            {' · '}{importFormatLabels[item.detected_format]} · {formatNumber(item.files.length)} 个文件 · <Bytes value={item.total_source_bytes} />
            {(item.is_local_id || !item.effective_aweme_id) && ' · 本地编号'}
            {item.metadata_only && ' · 仅元数据'}{item.overrides && ' · 已修正'}
            {item.creator_action && !unassigned && ` · → ${item.target_creator_nickname ?? item.target_creator_name}`}
            {item.diff.will_attach_creator && ' · 可补挂归属'}
          </small>
        </span>
        {unassigned ? <Pill tone="warn">待指定博主</Pill>
          : <Pill tone={item.match_status === 'merge_missing' ? 'progress' : statusTone(item.match_status)}>{importMatchLabels[item.match_status]}</Pill>}
        {draft && <small className="text-warn nowrap">未保存</small>}
        <ChevronDown size={16} className="import-candidate-chevron" aria-hidden="true" />
      </button>
    </div>
    {expanded && <div id={detailsId} className="import-candidate-details">
      {creatorAccountId && <div className="row wrap"><span>归属博主 · {item.target_creator_nickname ?? item.target_creator_name ?? '未分类'}
        {item.has_creator_override && ' · 已手动指定'}</span>
        <CreatorMapPopover title="调整博主归属" accountId={creatorAccountId} suggestedName={item.target_creator_name}
          disabled={disabled} canUnassign onSave={(creator_override) => onPatch({ creator_override })} />
        <ErrorNotice error={patchError} />
      </div>}
      <CandidateEditor {...{ item, draft, onDraft, onPatch, disabled, patchError }} />
      <CandidateFiles item={item} />
    </div>}
    <span className="sr-only">{workLabels[item.work_type]}</span>
  </li>
}

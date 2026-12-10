import { ChevronDown, ChevronUp, ExternalLink } from 'lucide-react'
import { useId, useState } from 'react'
import type { ImportItemPatch, ImportItemView, JsonObject } from '../../api/types'
import { formatNumber } from '../../utils/format'
import { assetLabels, errorText, importFormatLabels, importIdSourceLabels, importMatchLabels, statusTone, workLabels } from '../../utils/labels'
import { Bytes, ErrorNotice, Pill, Time } from '../ui'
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

export const selectableCandidate = ({ match_status }: ImportItemView) => match_status !== 'conflict' && match_status !== 'error'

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
  const source = item.overrides?.aweme_id ? 'override' : item.id_source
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
    <div className="row wrap"><h3>修正元数据</h3>{draft && <Pill tone="warn">未保存</Pill>}</div>
    <label className="field">作品 ID
      <input value={current.aweme_id} onChange={(event) => field('aweme_id', event.target.value)}
        inputMode="numeric" pattern="[0-9]{1,32}" maxLength={32} readOnly={disabled}
        title="请输入 1 至 32 位数字，或留空恢复识别值" />
      <small className="muted">ID 来源 · {source ? importIdSourceLabels[source] ?? source : '未识别'}。留空使用识别值。</small>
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
    <section className="stack tight"><h3>配对文件</h3>
      {item.files.length > 0 ? <ul className="import-file-list">
        {item.files.map((file) => <li key={file.rel_path} className="row wrap">
          <code className="grow break-text">{file.rel_path}</code>
          <Pill>{file.role ? assetLabels[file.role] : '元数据 / 附属文件'}</Pill>
          <span className="nowrap"><Bytes value={file.file_size_bytes} /></span>
        </li>)}
      </ul> : <p className="muted">没有配对文件。</p>}
    </section>
    {item.match_reason && item.match_reason !== item.error_code && <p className="muted">{errorText(item.match_reason, item.match_reason)}</p>}
    <ImportMessages warnings={item.warnings} errorCode={item.error_code} errorMessage={item.error_message} />
  </div>
}

export function ImportCandidate({ item, draft, onDraft, onPatch, disabled, patchError }: {
  item: ImportItemView; draft?: CandidateDraft; onDraft: (draft?: CandidateDraft) => void;
  onPatch: (patch: ImportItemPatch) => void; disabled: boolean; patchError: unknown
}) {
  const [expanded, setExpanded] = useState(false)
  const canSelect = selectableCandidate(item)
  const title = item.display_title || item.group_key
  const toggleSelected = (selected: boolean) => onPatch({ selected })
  return <li className="import-candidate">
    <div className="import-candidate-row">
      <input type="checkbox" checked={item.selected} disabled={!canSelect || disabled} onChange={(event) => toggleSelected(event.target.checked)}
        aria-label={`选择 ${title}`} />
      <ImportWorkIcon type={item.work_type} />
      <div className="stack tight import-candidate-title">
        <strong className="break-text">{title}</strong>
        <small className="muted">{item.author_nickname || '未知作者'} · <Time value={item.published_at} mode="short" /></small>
        <div className="row wrap">
          {item.is_local_id || !item.effective_aweme_id ? <Pill className="dashed">将生成本地 ID</Pill>
            : <code className="break-text">{item.effective_aweme_id}</code>}
          {item.overrides && <Pill>已修正</Pill>}{draft && <Pill tone="warn">未保存</Pill>}
        </div>
      </div>
      <div className="row wrap import-candidate-tags">
        <Pill tone={item.match_status === 'merge_missing' ? 'progress' : statusTone(item.match_status)}>{importMatchLabels[item.match_status]}</Pill>
        <Pill>{importFormatLabels[item.detected_format]}</Pill>
        {item.metadata_only && <Pill>仅元数据</Pill>}
      </div>
      <small className="muted nowrap import-file-count">{formatNumber(item.files.length)} 个文件 · <Bytes value={item.total_source_bytes} /></small>
      <div className="row import-candidate-actions">
        {canSelect && <button type="button" className="button small" disabled={disabled} onClick={() => toggleSelected(!item.selected)}>{item.selected ? '忽略' : '恢复'}</button>}
        <button type="button" className="button small icon-button" aria-label={expanded ? '收起候选详情' : '展开候选详情'} aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}>{expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}</button>
      </div>
    </div>
    {expanded && <div className="import-candidate-details">
      <CandidateEditor {...{ item, draft, onDraft, onPatch, disabled, patchError }} />
      <CandidateFiles item={item} />
    </div>}
    <span className="sr-only">{workLabels[item.work_type]}</span>
  </li>
}

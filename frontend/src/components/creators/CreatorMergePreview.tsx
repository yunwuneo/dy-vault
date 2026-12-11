import { ArrowRight } from 'lucide-react'
import type { CreatorView } from '../../api/types'
import { Avatar } from '../ui'
import { formatNumber } from '../../utils/format'

export function CreatorMergePreview({ source, target, sourceCount, overlap }: {
  source: CreatorView
  target: { nickname: string; avatar_url?: string | null; total_works?: number }
  sourceCount?: number | null; overlap?: number | null
}) {
  const count = sourceCount ?? source.total_works
  return <section className="panel creator-preview-card stack tight">
    <div className="creator-merge-preview">
      <div className="row"><Avatar url={source.avatar_url} name={source.nickname} size={40} />
        <div><strong>{source.nickname}</strong><div className="muted">{formatNumber(count)} 件作品</div></div></div>
      <ArrowRight size={18} aria-hidden="true" />
      <div className="row"><Avatar url={target.avatar_url} name={target.nickname} size={40} preview />
        <div><strong>{target.nickname}</strong>
          {target.total_works !== undefined && <div className="muted">{formatNumber(target.total_works)} 件作品</div>}</div></div>
    </div>
    <p className="muted">{overlap != null && target.total_works !== undefined
      ? `预计合并后有 ${formatNumber(target.total_works + count - overlap)} 件作品，其中 ${formatNumber(overlap)} 件重复作品会合并归属。`
      : target.total_works !== undefined ? '重复作品会在合并时去重。' : `绑定后会保留 ${formatNumber(count)} 件作品，后续同步按作品 ID 去重。`}
    {' '}已归档的媒体文件会保留。</p>
  </section>
}

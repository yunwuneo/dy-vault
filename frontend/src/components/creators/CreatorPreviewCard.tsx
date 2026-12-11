import type { ResolveCreatorView } from '../../api/types'
import { Avatar, CopyButton, Pill } from '../ui'
import { formatNumber } from '../../utils/format'

export function CreatorPreviewCard({ profile }: { profile: ResolveCreatorView }) {
  const existing = profile.existing_creator
  const local = profile.local_match_creator
  return <section className="panel creator-preview-card stack tight" aria-label="博主主页预览">
    <div className="row">
      <Avatar url={profile.avatar_preview_url} preview name={profile.nickname} size={56} />
      <div className="stack tight"><strong>{profile.nickname}</strong>
        {profile.unique_id && <small className="muted">@{profile.unique_id}</small>}
        {profile.signature && <p className="creator-signature-preview">{profile.signature}</p>}
        <small className="row muted">作品 {formatNumber(profile.aweme_count)} · <span className="mono">
          {profile.sec_uid.length > 9 ? `${profile.sec_uid.slice(0, 4)}…${profile.sec_uid.slice(-4)}` : profile.sec_uid}</span>
          <CopyButton value={profile.sec_uid} label="复制 sec_uid" iconOnly /></small>
      </div>
    </div>
    <div className="row wrap">
      {existing ? <Pill>{existing.state === 'unsubscribed' ? '已移出订阅' : '已订阅'}</Pill>
        : local ? <Pill>同名本地博主 · {local.nickname}</Pill> : <Pill tone="ok">可添加</Pill>}
      {(profile.is_private || profile.is_banned) && <small className="text-warn">主页当前不可访问</small>}
    </div>
  </section>
}

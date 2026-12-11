import { Archive, CircleUserRound } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { ImportCreatorOptions, ImportCreatorStrategy } from '../../api/types'
import { AccountBadge } from '../AccountBadge'
import { AccountSelect } from '../AccountSelect'
import { CreatorPicker } from '../creators/CreatorPicker'
import { useVault } from '../Layout/VaultProvider'

type DefaultCreator = { id?: number; name?: string }
export function ImportDefaultCreator({ accountId, value, onChange, disabled }: {
  accountId?: number; value: DefaultCreator; onChange: (value: DefaultCreator) => void; disabled?: boolean
}) {
  return <div className="stack tight">
    <CreatorPicker accountId={accountId} value={value.id} onChange={(id) => onChange({ id })} disabled={disabled || !accountId} />
    <label className="field">或新建本地博主
      <input maxLength={256} placeholder="输入博主名称" disabled={disabled || !accountId} value={value.name ?? ''}
        onChange={(event) => onChange({ name: event.target.value })} />
    </label>
  </div>
}

export function ImportTargetConfig({ target, disabled, onTarget, onAccount, onStrategy, onDefault }: {
  target: ImportCreatorOptions; disabled: boolean
  onTarget: (creator: boolean) => void; onAccount: (id?: number) => void
  onStrategy: (strategy: ImportCreatorStrategy) => void; onDefault: (value: DefaultCreator) => void
}) {
  const { nonArchivedAccounts, accounts } = useVault()
  const creator = target.target_mode === 'creator'
  const manual = target.creator_strategy === 'single_creator'
  const accountId = target.target_account_id ?? undefined
  const account = nonArchivedAccounts.find((entry) => entry.id === accountId)
  return <fieldset className="panel stack import-target" disabled={disabled} aria-labelledby="import-target-title">
    <h2 id="import-target-title">导入目标</h2>
    <div className="import-target-choices">
      <label className="import-target-choice"><input type="radio" name="import-target" checked={!creator} onChange={() => onTarget(false)} />
        <Archive size={18} /><span><strong>普通本地导入</strong><small>作品出现在作品库的「导入」来源</small></span></label>
      <label className="import-target-choice"><input type="radio" name="import-target" checked={creator} onChange={() => onTarget(true)} />
        <CircleUserRound size={18} /><span><strong>导入为博主作品</strong><small>归入指定账号，在「博主」页浏览</small></span></label>
    </div>
    {creator && <div className="stack">
      <div className="row wrap"><strong>归属账号</strong>
        {nonArchivedAccounts.length === 1 && account ? <AccountBadge account={account} label />
          : <AccountSelect accounts={nonArchivedAccounts} value={accountId} label="归属账号" onChange={onAccount} />}
      </div>
      {accounts.loading && <small className="muted">正在读取账号…</small>}
      {!accounts.loading && !nonArchivedAccounts.length && <p className="notice tone-warn">请先添加一个抖音账号。 <Link to="/settings#account">前往设置</Link></p>}
      <div className="segmented import-strategy" role="group" aria-label="博主分类方式">
        <button type="button" className={!manual ? 'selected' : ''} aria-pressed={!manual} onClick={() => onStrategy('auto_dir')}>按一级子目录识别博主</button>
        <button type="button" className={manual ? 'selected' : ''} aria-pressed={manual} onClick={() => onStrategy('single_creator')}>整批归入单个博主</button>
      </div>
      {manual ? <ImportDefaultCreator accountId={account?.id} value={{ id: target.default_creator_id ?? undefined, name: target.default_creator_name ?? undefined }}
        onChange={onDefault} disabled={disabled} />
        : <small className="muted">预检会优先识别元数据中的作者，再参考目录名称。</small>}
      <pre className="import-tree-hint" aria-label="目录结构示例">
        {'抖音备份/'}{manual && <span className="to"> → 整批归入指定博主</span>}
        {'\n├─ 小林/'}{!manual && <span className="to"> → 博主「小林」</span>}
        {'\n│  ├─ 7301….mp4\n│  └─ 7301….json\n├─ 阿杰/'}{!manual && <span className="to"> → 博主「阿杰」</span>}
        {'\n└─ 散落视频.mp4'}{!manual && <span className="loose"> → 未分类</span>}
      </pre>
    </div>}
  </fieldset>
}

export function importTargetIssue(target: ImportCreatorOptions) {
  if (target.target_mode !== 'creator') return
  if (!target.target_account_id) return '请选择归属账号。'
  if (target.creator_strategy === 'single_creator' && !target.default_creator_id && !target.default_creator_name?.trim()) {
    return '请选择或新建博主。'
  }
}

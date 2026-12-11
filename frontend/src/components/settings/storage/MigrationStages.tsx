import { CheckCircle2 } from 'lucide-react'
import type { CSSProperties } from 'react'

export function MigrationStages({ steps, current }: { steps: string[]; current: number }) {
  return <>
    <ol className="migration-stages" aria-label="迁移阶段" style={{ '--stage-count': steps.length } as CSSProperties}>
      {steps.map((step, index) => <li className="migration-stage" key={step}
        data-state={index < current ? 'done' : index === current ? 'active' : 'pending'}
        aria-current={index === current ? 'step' : undefined}>
        {index < current ? <CheckCircle2 size={14} className="storage-stage-complete" aria-hidden="true" /> : <span className="stage-marker" aria-hidden="true" />}
        <span>{step}</span>
      </li>)}
    </ol>
    <div className="migration-stages-compact">
      <span>步骤 {current + 1}/{steps.length} · {steps[current]}</span>
      <span className="row tight" aria-hidden="true">{steps.map((step, index) =>
        <i className={`status-dot tone-${index < current ? 'ok' : index === current ? 'progress' : 'neutral'}`} key={step} />)}</span>
    </div>
  </>
}

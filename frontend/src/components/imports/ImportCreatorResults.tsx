import type { ImportBatchView } from '../../api/types'
import { CreatorChip } from '../creators/CreatorChip'

export function ImportCreatorResults({ batch }: { batch: ImportBatchView }) {
  if (!batch.committed_creators?.length) return null
  return <section className="panel stack" aria-label="作品已归入的博主">
    <h2>作品已归入的博主</h2>
    <div className="row wrap">{batch.committed_creators.map((creator) =>
      <CreatorChip key={creator.id} id={creator.id} name={creator.nickname} local={creator.is_local} count={creator.works_attached} />)}</div>
  </section>
}

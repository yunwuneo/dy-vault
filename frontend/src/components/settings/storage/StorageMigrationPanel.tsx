import type { StorageMigrationDetailView } from '../../../api/types'
import { StorageMigrationProgress } from './StorageMigrationProgress'
import { StorageMigrationResult } from './StorageMigrationResult'

export function StorageMigrationPanel({ active, result, onChanged, onDismiss, onRetry, onCleanup }: {
  active: StorageMigrationDetailView | null
  result: StorageMigrationDetailView | null
  onChanged: (migration: StorageMigrationDetailView) => void
  onDismiss: (migration: StorageMigrationDetailView) => void
  onRetry: (migration: StorageMigrationDetailView) => void
  onCleanup?: (migration: StorageMigrationDetailView) => void
}) {
  if (active) return <StorageMigrationProgress key={active.id} migration={active} onChanged={onChanged} />
  return result ? <StorageMigrationResult migration={result} onDismiss={() => onDismiss(result)} onRetry={() => onRetry(result)}
    onCleanup={onCleanup && result.can_cleanup_source ? () => onCleanup(result) : undefined} /> : null
}

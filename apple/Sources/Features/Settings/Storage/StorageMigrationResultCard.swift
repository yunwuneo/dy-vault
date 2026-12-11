import DyVaultCore
import SwiftUI

struct StorageMigrationResultCard: View {
    let migration: StorageMigrationDetailView
    let workspace: VaultWorkspace
    let retry: (StorageMigrationDetailView, Bool) -> Void
    let failures: (StorageMigrationDetailView) -> Void
    let cleanup: (StorageMigrationDetailView) -> Void

    private var summary: StorageMigrationView { migration.summary }
    private var result: StatusPresentation {
        if storageResultIssue(migration: summary) == .cleanup {
            return .init("旧目录清理未完成", .warn, "exclamationmark.triangle")
        }
        switch summary.status {
        case .succeeded: return .init("媒体库已切换", .ok, "checkmark.circle")
        case .failed: return .init("迁移失败", .danger, "xmark.circle")
        case .canceled: return .init("迁移已取消", .neutral, "stop.circle")
        case .interrupted: return .init("迁移已中断", .warn, "exclamationmark.triangle")
        default: return .init("存储操作已结束", .neutral, "info.circle")
        }
    }

    var body: some View {
        ConsolePanel(title: "操作结果 #\(migration.id)") {
            StatusBadge(result)
            StorageRouteCard(source: migration.sourcePath, target: migration.targetPath, compact: true)
            if storageResultIssue(migration: summary) == .cleanup {
                Text(StoragePresentation.error(nil, summary.cleanupErrorMessage ?? "部分旧文件仍保留在源目录。"))
                    .foregroundStyle(VaultColors.warnText)
            } else if let message = summary.errorMessage ?? summary.errorCode {
                Text(StoragePresentation.error(summary.errorCode, message)).foregroundStyle(result.tone.text)
            } else if summary.status == .succeeded && summary.orphanWorksCount > 0 {
                Text("\(summary.orphanWorksCount.formatted()) 个作品在新目录缺少媒体。").foregroundStyle(VaultColors.warnText)
            }
            VaultFlowLayout(spacing: 12) {
                if migration.hasFailureDetails {
                    Button("查看失败明细 (\(migration.failureCount.formatted()))") { failures(migration) }
                }
                if storageResultIssue(migration: summary) == .migration {
                    Button("重新检测路径") { retry(migration, true) }
                    Button(summary.mode == .switchOnly ? "重试切换" : "重试迁移") { retry(migration, false) }
                }
                if storageResultIssue(migration: summary) == .cleanup, summary.canCleanupSource {
                    Button("重试清理…") { cleanup(migration) }
                        .disabled(workspace.sourceCleanupIssue(migration) != nil)
                }
                Button("知道了") { workspace.markStorageResultRead(summary) }
            }
            .buttonStyle(.borderless)
        }
    }
}

extension StorageMigrationDetailView {
    var failureCount: Int { failures.count + cleanupFailures.count }
    var hasFailureDetails: Bool { failureCount > 0 || summary.failuresTruncated }
}

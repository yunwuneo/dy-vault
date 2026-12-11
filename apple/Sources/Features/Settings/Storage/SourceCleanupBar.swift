import DyVaultCore
import SwiftUI

struct SourceCleanupBar: View {
    let workspace: VaultWorkspace
    let migration: StorageMigrationDetailView
    let cleanup: () -> Void
    @State private var confirmStop = false

    private var summary: StorageMigrationView { migration.summary }
    private var running: Bool { summary.cleanupStatus == .running }
    private var stopping: Bool { workspace.session.migrationProgress.isCancellationRequested(summary) }
    private var incomplete: Bool { storageResultIssue(migration: summary) == .cleanup }
    private var blocked: String? { workspace.sourceCleanupIssue(migration) }

    var body: some View {
        ConsolePanel(title: running ? "清理旧目录" : incomplete ? "旧目录清理未完成" : "旧目录仍保留为备份") {
            if running {
                let status = StoragePresentation.operation(summary, workspace: workspace)
                StatusBadge(status, pulse: !stopping)
            }
            StoragePathView(path: migration.sourcePath, wrap: true, copyable: true, router: workspace.router)
            Text("迁移清单 \(summary.sourceManifestFiles.formatted()) 个文件 · 旧副本最多约 \(VaultFormat.bytes(summary.estimatedSourceBytes))")
                .font(.caption).foregroundStyle(VaultColors.textSecondary)
            if running {
                let processed = summary.cleanupFilesDeleted + summary.cleanupFilesSkipped + summary.cleanupFilesFailed
                if summary.sourceManifestFiles > 0 {
                    ProgressView(value: VaultFormat.ratio(processed, summary.sourceManifestFiles)) {
                        Text("已处理 \(processed.formatted()) / \(summary.sourceManifestFiles.formatted()) 个文件")
                    }
                } else {
                    ProgressView("正在处理旧文件…")
                }
                Text("已释放 \(VaultFormat.bytes(summary.cleanupBytesFreed))").vaultNumber(.subheadline)
                if stopping { Text("完成当前文件后停止。").font(.caption) }
                Button(stopping ? "正在停止…" : "停止清理", systemImage: "stop.circle") { confirmStop = true }
                    .disabled(stopping || !workspace.canRequestStorage)
            } else {
                VaultFlowLayout(spacing: 12) {
                    Button("保留备份，不再提示") { workspace.hideBackup(summary) }
                    Button(incomplete ? "重试清理…" : "清理旧目录文件…", action: cleanup).disabled(blocked != nil)
                }
                if let blocked { Text(blocked).font(.caption).foregroundStyle(VaultColors.textSecondary) }
            }
        }
        .confirmationDialog("停止清理旧目录？", isPresented: $confirmStop, titleVisibility: .visible) {
            Button("确认停止", role: .destructive) {
                guard !stopping, workspace.storageStatus?.activeMigration?.id == migration.id, running else { return }
                Task { await cancelStorageOperation(summary, workspace: workspace) }
            }.disabled(stopping || !running || !workspace.canRequestStorage)
            Button("继续清理", role: .cancel) {}
        } message: {
            Text("媒体库已切换到新路径。停止后，剩余旧文件可稍后手动清理。")
        }
    }
}

extension StorageMigrationView {
    var sourceManifestFiles: Int64 { filesCopied + filesSkipped }

    var estimatedSourceBytes: Int64 {
        let copiedAfterCleanup = max(0, bytesCopied - cleanupBytesFreed)
        let freedBeyondCopied = max(0, cleanupBytesFreed - bytesCopied)
        return copiedAfterCleanup + max(0, bytesSkipped - freedBeyondCopied)
    }
}

extension VaultWorkspace {
    func sourceCleanupIssue(_ migration: StorageMigrationDetailView) -> String? {
        if !canRequestStorage { return "当前连接无法管理存储。" }
        if storageOperationActive { return "请等待当前存储操作完成。" }
        if storageStatus?.library.available != true { return "当前媒体库不可访问，暂时无法清理旧目录。" }
        if !migration.summary.canCleanupSource {
            return StoragePresentation.error(migration.summary.cleanupBlockedReason, "此记录的源目录暂时无法清理。")
        }
        return nil
    }
}

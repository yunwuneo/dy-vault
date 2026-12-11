import DyVaultCore
import SwiftUI

struct SourceCleanupConfirmSheet: View {
    @Environment(\.dismiss) private var dismiss
    let workspace: VaultWorkspace
    let migration: StorageMigrationDetailView
    let onSubmitted: () -> Void
    @State private var confirmed = false
    @State private var state = StorageConfirmationState()

    private var live: StorageMigrationDetailView {
        let latest = workspace.storageStatus?.latestMigration
        return latest?.id == migration.id ? latest ?? migration : migration
    }

    var body: some View {
        StorageSheet(router: workspace.router, title: "清理旧目录文件", pending: state.submitting) {
            ConsolePanel(title: "清理范围") {
                Text("旧目录").font(.caption).foregroundStyle(VaultColors.textSecondary)
                StoragePathView(path: migration.sourcePath, wrap: true, copyable: true, router: workspace.router)
                Text("当前媒体库").font(.caption).foregroundStyle(VaultColors.textSecondary)
                StoragePathView(path: migration.targetPath, wrap: true)
                LabeledContent("迁移清单", value: "\(live.summary.sourceManifestFiles.formatted()) 个文件")
                LabeledContent("旧副本估算上限", value: VaultFormat.bytes(live.summary.estimatedSourceBytes))
            }
            StorageMessage(message: "只删除清单中与新路径副本校验一致的旧文件。此操作不可撤销。",
                           tone: .warn, icon: "exclamationmark.triangle")
            Toggle("我已确认新路径可正常播放，可以删除旧目录中的副本。", isOn: $confirmed)
                .disabled(state.submitting)
            if let issue = state.issue { StorageMessage(message: issue, tone: .danger, icon: "exclamationmark.circle") }
            if let reason = workspace.sourceCleanupIssue(live) {
                Text(reason).font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            Button("删除旧目录文件", role: .destructive) { Task { await submit() } }
                .buttonStyle(.borderedProminent)
                .disabled(state.submitting || !confirmed || workspace.sourceCleanupIssue(live) != nil)
            if state.submitting { ProgressView("正在提交…") }
        }
    }

    private func submit() async {
        guard confirmed, workspace.sourceCleanupIssue(live) == nil else { return }
        await state.submit(in: workspace) {
            let result = try await workspace.session.api.cleanupStorageSource(migration.id,
                .init(confirmSourcePath: migration.sourcePath))
            await workspace.didChangeStorageMigration(result)
            dismiss()
            onSubmitted()
        }
    }
}

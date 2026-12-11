import DyVaultCore
import SwiftUI

struct MigrationHistorySection: View {
    let workspace: VaultWorkspace
    let failures: (StorageMigrationDetailView) -> Void
    let cleanup: (StorageMigrationDetailView) -> Void
    @State private var expanded = false
    @State private var pages = ConsolePages<StorageMigrationDetailView>()

    var body: some View {
        DisclosureGroup("迁移记录", isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: VaultSpacing.md) {
                ForEach(pages.items) { migration in row(migration) }
                ConsolePageFooter(pages: pages, empty: "还没有迁移记录。", refresh: { await load() },
                                  loadMore: { await load(more: true) })
            }.padding(.top, 8)
        }
        .padding(VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard()
        .task(id: expanded) {
            guard expanded, workspace.canRequestStorage else { return }
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.storageMigrations, .resync]) {
                guard !Task.isCancelled, workspace.canRequestStorage else { return }
                await load()
            }
        }
    }

    private func row(_ migration: StorageMigrationDetailView) -> some View {
        let summary = migration.summary
        return VStack(alignment: .leading, spacing: 8) {
            VaultFlowLayout(spacing: 10) {
                Text("#\(migration.id) · \(summary.mode == .switchOnly ? "切换路径" : "迁移媒体")").font(.subheadline.weight(.semibold))
                StatusBadge(status(summary))
                Text(summary.createdAt.formatted(date: .abbreviated, time: .shortened))
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            StorageRouteCard(source: migration.sourcePath, target: migration.targetPath, compact: true)
            VaultFlowLayout(spacing: 12) {
                if migration.hasFailureDetails { Button("查看失败明细") { failures(migration) } }
                if summary.canCleanupSource {
                    Button(storageResultIssue(migration: summary) == .cleanup ? "重试清理…" : "清理旧目录文件…") {
                        cleanup(migration)
                    }.disabled(workspace.sourceCleanupIssue(migration) != nil)
                }
            }.buttonStyle(.borderless)
        }
        .padding(VaultSpacing.sm)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard(radius: VaultRadius.md)
    }

    private func status(_ summary: StorageMigrationView) -> StatusPresentation {
        if summary.isOperationActive { return StoragePresentation.operation(summary, workspace: workspace) }
        if storageResultIssue(migration: summary) == .cleanup { return .init("清理未完成", .warn, "exclamationmark.triangle") }
        switch summary.status {
        case .succeeded: return .init("已完成", .ok, "checkmark.circle")
        case .failed: return .init("失败", .danger, "xmark.circle")
        case .canceled: return .init("已取消", .neutral, "stop.circle")
        case .interrupted: return .init("已中断", .warn, "exclamationmark.triangle")
        default: return .init("状态未知", .neutral, "questionmark.circle")
        }
    }

    private func load(more: Bool = false) async {
        guard workspace.canRequestStorage else { return }
        await pages.load(more: more) { page in
            try Task.checkCancellation()
            guard workspace.canRequestStorage else { throw CancellationError() }
            do {
                return try await workspace.session.api.storageMigrations(page: page, pageSize: 10)
            } catch {
                workspace.handleStorageAccessError(error)
                throw error
            }
        }
    }
}

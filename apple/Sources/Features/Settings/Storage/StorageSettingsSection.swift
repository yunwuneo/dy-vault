import DyVaultCore
import SwiftUI

struct StorageSettingsSection: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    let anchor: StorageSettingsAnchor
    let request: Int
    @State private var draft: StorageTargetDraft?
    @State private var resetPresented = false
    @State private var cleanup: StorageMigrationDetailView?
    @State private var failures: StorageMigrationDetailView?
    @State private var scrollTarget: String?
    @State private var scrollRequest = 0
    @State private var rechecking = false
    @State private var coolingDown = false

    private let topAnchor = "storage-section-top"
    private let migrationAnchor = "storage-migration-anchor"
    private let formAnchor = "storage-target-form"
    private var router: VaultRouter { workspace.router }
    private var forbidden: Bool { workspace.storageAccess == .forbidden || !workspace.session.capabilities.canManageStorage }
    private var recheckDisabled: Bool { rechecking || coolingDown || !workspace.canRequestStorage }

    private struct ScrollScope: Equatable {
        let anchor: StorageSettingsAnchor
        let request: Int
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                VStack(alignment: .leading, spacing: VaultSpacing.md) {
                    GlobalBannersView(workspace: workspace)
                    if forbidden {
                        readOnlySummary.id(topAnchor)
                    } else {
                        header.id(topAnchor)
                        if let storage = workspace.storageStatus { content(storage) }
                    }
                }
                .frame(maxWidth: 1000, alignment: .leading).padding()
                .frame(maxWidth: .infinity)
            }
            .task(id: scrollRequest) {
                guard let scrollTarget else { return }
                await Task.yield()
                guard !Task.isCancelled else { return }
                withAnimation(reduceMotion ? nil : .default) { reader.scrollTo(scrollTarget, anchor: .top) }
            }
        }
        .onChange(of: ScrollScope(anchor: anchor, request: request), initial: true) {
            scroll(anchor == .migration && !forbidden ? migrationAnchor : topAnchor)
        }
        .onChange(of: workspace.storageStatus != nil) {
            if anchor == .migration && !forbidden { scroll(migrationAnchor) }
        }
        .onChange(of: forbidden) {
            if forbidden { resetPresented = false; cleanup = nil; failures = nil; draft = nil }
        }
        .task(id: shouldPoll) {
            while shouldPoll && !Task.isCancelled {
                await workspace.refreshStorage()
                do { try await Task.sleep(for: .seconds(4)) } catch { return }
            }
        }
        .sheet(isPresented: $resetPresented) {
            ResetDefaultStorageSheet(workspace: workspace, onSubmitted: showMigration)
        }
        .sheet(item: $cleanup) { selection in
            SourceCleanupConfirmSheet(workspace: workspace, migration: selection, onSubmitted: showMigration)
        }
        .sheet(item: $failures) { migration in
            MigrationFailuresSheet(migration: migration, router: router)
        }
        .refreshable { if !forbidden { await workspace.refreshStorage() } }
        .onAppear { workspace.showingStorageSettings = true }
        .onDisappear { workspace.showingStorageSettings = false }
    }

    private var shouldPoll: Bool {
        (draft != nil || resetPresented) && workspace.canRequestStorage && workspace.session.isForeground
    }

    private var header: some View {
        ConsolePanel(title: "存储与迁移") {
            VaultFlowLayout(spacing: 12) {
                if let storage = workspace.storageStatus {
                    let status = StoragePresentation.status(storage, workspace: workspace)
                    StatusBadge(status, pulse: status.tone == .progress)
                }
                Button("重新检测", systemImage: "arrow.clockwise", action: recheck).disabled(recheckDisabled)
                if rechecking || (workspace.storageStatus == nil && workspace.storageError == nil) {
                    ProgressView("正在读取存储状态…")
                }
            }
            if let issue = workspace.storageError {
                StorageMessage(message: issue, tone: .warn, icon: "exclamationmark.triangle")
            }
        }
    }

    @ViewBuilder private func content(_ storage: StorageStatusView) -> some View {
        if storage.health != .online {
            StorageUnavailableNoticeView(storage: storage, router: router, recheckDisabled: recheckDisabled,
                                         operationActive: workspace.storageOperationActive, recheck: recheck,
                                         change: openTarget, reset: { resetPresented = true })
        }
        StorageOverviewCard(storage: storage, workspace: workspace, formOpen: draft != nil, toggleForm: {
            if draft == nil { openTarget() } else { draft = nil }
        }, reset: { resetPresented = true })
        migrationCards(storage).id(migrationAnchor)
        if let draft {
            StorageTargetFormCard(workspace: workspace, draft: draft, onSubmitted: showMigration, onNavigate: { self.draft = nil })
                .id(draft.id)
                .id(formAnchor)
        }
        MigrationHistorySection(workspace: workspace, failures: { failures = $0 }, cleanup: { cleanup = $0 })
    }

    private func migrationCards(_ storage: StorageStatusView) -> some View {
        VStack(alignment: .leading, spacing: VaultSpacing.md) {
            if let active = storage.activeMigration {
                if active.summary.cleanupStatus == .running {
                    SourceCleanupBar(workspace: workspace, migration: active, cleanup: { cleanup = active })
                        .id(StoragePresentation.dismissalKey(active.summary))
                } else {
                    StorageMigrationProgressCard(workspace: workspace, detail: active).id(active.id)
                }
            } else if let latest = storage.latestMigration {
                if !workspace.isStorageResultRead(latest.summary) {
                    StorageMigrationResultCard(migration: latest, workspace: workspace, retry: retry,
                                               failures: { failures = $0 }, cleanup: { cleanup = $0 })
                }
                if (latest.summary.canCleanupSource || latest.summary.cleanupStatus == .pending
                    || storageResultIssue(migration: latest.summary) == .cleanup), !workspace.isBackupHidden(latest.summary) {
                    SourceCleanupBar(workspace: workspace, migration: latest, cleanup: { cleanup = latest })
                }
            }
        }
    }

    private var readOnlySummary: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.md) {
            ConsolePanel(title: "存储管理需要密码登录") {
                Label("当前 API Key 连接仅能查看基础存储摘要。", systemImage: "lock.shield").font(.subheadline)
                Button("切换密码登录", action: router.openPasswordLogin).buttonStyle(.borderedProminent)
            }
            ConsolePanel(title: "媒体库摘要") {
                if let stats = workspace.stats {
                    StatusBadge(StoragePresentation.health(stats.storageStatus))
                    if stats.storageMigrationActive { StatusBadge(.init("迁移中", .progress, "arrow.left.arrow.right"), pulse: true) }
                    LabeledContent("作品", value: stats.totalWorks.formatted())
                    LabeledContent("归档大小", value: VaultFormat.bytes(stats.totalSizeBytes))
                    LabeledContent("媒体库可用空间", value: stats.storageStatus == .offline ? "媒体库不可访问" : VaultFormat.bytes(stats.libraryFreeBytes))
                    LabeledContent("数据卷可用空间", value: VaultFormat.bytes(stats.dataFreeBytes))
                } else {
                    ProgressView("正在读取概览统计…")
                }
            }
        }
    }

    private func recheck() {
        guard !recheckDisabled else { return }
        rechecking = true
        coolingDown = true
        Task {
            await workspace.reloadStorage()
            rechecking = false
        }
        Task {
            try? await Task.sleep(for: .seconds(3))
            coolingDown = false
        }
    }

    private func openTarget() {
        draft = .init(mode: workspace.storageOffline ? .switchOnly : .migrate)
        scroll(formAnchor)
    }

    private func retry(_ migration: StorageMigrationDetailView, recheck: Bool) {
        draft = .init(mode: workspace.storageOffline ? .switchOnly : migration.summary.mode,
                      path: migration.targetPath, recheck: recheck)
        scroll(formAnchor)
    }

    private func showMigration() {
        draft = nil
        resetPresented = false
        scroll(migrationAnchor)
    }

    private func scroll(_ target: String) {
        scrollTarget = target
        scrollRequest += 1
    }
}

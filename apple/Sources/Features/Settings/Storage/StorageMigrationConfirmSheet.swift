import DyVaultCore
import SwiftUI

struct StorageTargetConfirmation: Identifiable {
    let id = UUID()
    let scope: StorageProbeScope
    let probe: StorageProbeView
    let target: String
    let options: StorageMigrationOptions
    let discard: Bool
    let stagedIDs: Set<RecordID>
}

@MainActor @Observable
final class StorageConfirmationState {
    var nonEmpty = false
    var mismatch = false
    var cleanup = false
    var discard = false
    private(set) var needsNonEmpty = false
    private(set) var needsMismatch = false
    private(set) var needsDiscard = false
    private(set) var issue: String?
    private(set) var submitting = false

    init(discard: Bool = false) { self.discard = discard }

    func submit(in workspace: VaultWorkspace, perform: () async throws -> Void) async {
        guard !submitting, workspace.canRequestStorage else { return }
        submitting = true
        issue = nil
        defer { submitting = false }
        do {
            try await perform()
        } catch {
            guard !Task.isCancelled else { return }
            workspace.handleStorageAccessError(error)
            issue = vaultErrorMessage(error)
            guard case .api(409, let code, _, _, _) = error as? DyVaultError,
                  ["STORAGE_CONFIRMATION_REQUIRED", "STORAGE_BUSY", "STORAGE_IMPORT_STAGING_ACTIVE", "STORAGE_MIGRATION_ACTIVE"].contains(code)
            else { return }
            let api = error as? DyVaultError
            let requirement = api?.storageConfirmationRequirement
            if code == "STORAGE_CONFIRMATION_REQUIRED" {
                let serverNonEmpty = requirement?.requiresNonEmptyConfirmation ?? true
                let serverMismatch = requirement?.requiresMismatchConfirmation ?? true
                needsNonEmpty = needsNonEmpty || serverNonEmpty
                needsMismatch = needsMismatch || serverMismatch
                if serverNonEmpty { nonEmpty = false }
                if serverMismatch { mismatch = false }
            }
            let staged = code == "STORAGE_IMPORT_STAGING_ACTIVE" || api?.storageStagedBatchIDs.isEmpty == false
            needsDiscard = needsDiscard || staged
            if staged { discard = false }
            await workspace.refreshStorage()
        }
    }
}

struct StorageConfirmationChecks: View {
    @Bindable var state: StorageConfirmationState
    var nonEmpty = false
    var mismatch = false
    var cleanup = false
    var migration = false

    var body: some View {
        if nonEmpty || state.needsNonEmpty || mismatch || state.needsMismatch || cleanup {
            ConsolePanel(title: "确认影响") {
                if cleanup {
                    Toggle("我确认切换成功后删除源目录中已校验的副本。此操作无法撤销。", isOn: $state.cleanup)
                }
                if nonEmpty || state.needsNonEmpty {
                    Toggle("我确认使用含有其他文件或目录的目标路径。", isOn: $state.nonEmpty)
                }
                if mismatch || state.needsMismatch {
                    Toggle(migration ? "我确认使用归档标识可能不同的目标路径。"
                           : "我确认使用此目录，了解缺少媒体的作品可能暂时无法播放。", isOn: $state.mismatch)
                }
            }
        }
    }

    var unconfirmed: Bool {
        ((nonEmpty || state.needsNonEmpty) && !state.nonEmpty)
            || ((mismatch || state.needsMismatch) && !state.mismatch) || (cleanup && !state.cleanup)
    }
}

struct StorageSheet<Content: View>: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var sizeClass
    let router: VaultRouter
    let title: String
    var pending = false
    @ViewBuilder let content: Content

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: VaultSpacing.md) { content }
                    .padding()
                    .frame(maxWidth: 660, alignment: .leading)
                    .frame(maxWidth: .infinity)
            }
            .background(VaultColors.vaultCanvas)
            .navigationTitle(title)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }.disabled(pending)
                }
            }
        }
        .interactiveDismissDisabled(pending)
        .onChange(of: pending, initial: true) { router.sheetDismissDisabled = pending }
        .onDisappear { router.sheetDismissDisabled = false }
        .overlay(alignment: sizeClass == .compact ? .top : .bottomTrailing) { ToastOverlay(router: router) }
        #if os(macOS)
        .frame(minWidth: 490, idealWidth: 620, minHeight: 430, idealHeight: 590)
        #endif
    }
}

struct StorageMigrationConfirmSheet: View {
    @Environment(\.dismiss) private var dismiss
    let workspace: VaultWorkspace
    let confirmation: StorageTargetConfirmation
    let currentProbe: () -> Bool
    let onSubmitted: () -> Void
    let onNavigate: () -> Void
    @State private var state: StorageConfirmationState

    init(workspace: VaultWorkspace, confirmation: StorageTargetConfirmation, currentProbe: @escaping () -> Bool,
         onSubmitted: @escaping () -> Void, onNavigate: @escaping () -> Void) {
        self.workspace = workspace
        self.confirmation = confirmation
        self.currentProbe = currentProbe
        self.onSubmitted = onSubmitted
        self.onNavigate = onNavigate
        _state = State(initialValue: .init(discard: confirmation.discard))
    }

    private var migrate: Bool { confirmation.scope.mode == .migrate }
    private var probe: StorageProbeView { confirmation.probe }
    private var checks: StorageConfirmationChecks {
        .init(state: state, nonEmpty: probe.requiresNonEmptyConfirmation,
              mismatch: (probe.requiresMismatchConfirmation && (!migrate || probe.vaultID != nil))
                || (!migrate && switchImpact(probe: probe).risky),
              cleanup: migrate && confirmation.options.sourcePolicy == .deleteSource, migration: migrate)
    }

    var body: some View {
        @Bindable var state = state
        StorageSheet(router: workspace.router, title: migrate ? "确认迁移媒体库" : "确认切换存储路径", pending: state.submitting) {
            StorageRouteCard(source: confirmation.scope.configuredPath, target: confirmation.target, wrap: true,
                             targetMeta: [probe.fsType, "可用 " + StoragePresentation.bytes(probe.freeBytes)]
                                .compactMap { $0 }.joined(separator: " · "))
            if let storage = workspace.storageStatus {
                facts(storage)
                checks.disabled(state.submitting)
                StorageSubmitBlockersView(blockers: storage.blockers, router: workspace.router, requireDiscard: state.needsDiscard,
                                          discard: $state.discard, onNavigate: { dismiss(); onNavigate() })
                    .disabled(state.submitting)
                .onChange(of: storage.blockers.stagedUploadBatches, initial: true) { old, new in
                    let previouslyApproved = old == new ? confirmation.stagedIDs : Set(old)
                    if !Set(new).isSubset(of: previouslyApproved) { state.discard = false }
                }
            }
            if let issue = state.issue { StorageMessage(message: issue, tone: .danger, icon: "exclamationmark.circle") }
            if let reason { Text(reason).font(.caption).foregroundStyle(VaultColors.textSecondary) }
            Button(migrate ? "开始迁移" : "确认切换") { Task { await submit() } }
                .buttonStyle(.borderedProminent).disabled(state.submitting || reason != nil)
            if state.submitting { ProgressView("正在提交…") }
        }
    }

    private func facts(_ storage: StorageStatusView) -> some View {
        let impact = switchImpact(probe: probe)
        return ConsolePanel(title: "操作摘要") {
            if migrate {
                LabeledContent("库中作品", value: storage.worksCount.formatted())
                LabeledContent("已归档媒体文件", value: storage.mediaFilesCount.formatted())
                LabeledContent("媒体总大小", value: VaultFormat.bytes(storage.mediaTotalBytes))
                if let free = probe.freeBytes, let required = probe.estimatedRequiredBytes {
                    LabeledContent("迁移后预计剩余", value: VaultFormat.bytes(max(0, free - max(0, required - (probe.reserveBytes ?? 0)))))
                }
                StorageMessage(message: "迁移期间将暂停新的同步、下载与导入。切换前可取消迁移。", tone: .progress)
            } else {
                LabeledContent("库中已归档作品", value: probe.dbReadyWorksCount.formatted())
                LabeledContent("目标抽样匹配", value: "\(probe.sampleMatchedWorks)/\(probe.sampleCheckedWorks)")
                StorageMessage(message: impact.message + "现有媒体文件会留在源目录。", tone: impact.tone)
            }
        }
    }

    private var reason: String? {
        guard workspace.canRequestStorage, let storage = workspace.storageStatus else { return "当前连接无法管理存储。" }
        if !currentProbe() { return "检测条件已修改，请返回重新检测。" }
        if workspace.storageOperationActive { return "请等待当前存储操作结束。" }
        if migrate && (storage.health == .offline || (storage.health != .online && confirmation.options.sourcePolicy == .deleteSource)) {
            return "源媒体库状态已变化，请返回修改迁移方式。"
        }
        if storage.blockers.hasActiveTasks { return "请等待现有任务结束。" }
        if (state.needsDiscard || !storage.blockers.stagedUploadBatches.isEmpty) && !state.discard {
            return "请先处理暂存批次或确认放弃。"
        }
        return checks.unconfirmed ? "请勾选所需确认项。" : nil
    }

    private func submit() async {
        guard reason == nil, let target = probe.path, target == confirmation.target else { return }
        await state.submit(in: workspace) {
            if migrate {
                let options = confirmation.options
                let migration = try await workspace.session.api.startStorageMigration(.init(
                    targetPath: target, sourcePolicy: options.sourcePolicy, conflictPolicy: options.conflictPolicy,
                    verifyReadback: options.verifyReadback, allowMissingSourceFiles: options.allowMissing,
                    confirmNonEmpty: state.nonEmpty, confirmMismatch: state.mismatch, discardStagedUploads: state.discard))
                await workspace.didChangeStorageMigration(migration)
                workspace.router.notify("迁移任务 #\(migration.id) 已开始")
            } else {
                try await workspace.performStorageSwitch {
                    try await workspace.session.api.switchStorage(.init(targetPath: target, confirmNonEmpty: state.nonEmpty,
                        confirmMismatch: state.mismatch, discardStagedUploads: state.discard))
                }
            }
            dismiss()
            onSubmitted()
        }
    }
}

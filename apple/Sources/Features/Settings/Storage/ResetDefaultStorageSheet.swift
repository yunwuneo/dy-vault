import DyVaultCore
import SwiftUI

struct ResetDefaultStorageSheet: View {
    @Environment(\.dismiss) private var dismiss
    let workspace: VaultWorkspace
    let onSubmitted: () -> Void
    @State private var state = StorageConfirmationState()
    @State private var probe = StorageProbeState()

    var body: some View {
        @Bindable var state = state
        StorageSheet(router: workspace.router, title: "恢复默认路径", pending: state.submitting) {
            if let storage = workspace.storageStatus {
                let scope = scope(for: storage)
                let current = probe.current(for: scope)
                let impact = current.flatMap { $0.valid ? switchImpact(probe: $0) : nil }
                let samePath = storage.configuredPath == storage.defaultPath
                let checks = confirmations(current, impact: impact, storage: storage, samePath: samePath)
                let reason = submissionIssue(storage, checks: checks, current: current)
                StorageRouteCard(source: scope.configuredPath, target: current?.path ?? scope.path, wrap: true,
                                 targetMeta: "部署环境中的默认媒体库")
                StorageMessage(message: samePath ? "默认路径与当前库位置相同，将恢复使用部署环境配置。"
                               : "媒体库将切换到默认路径，当前目录中的文件会保留原位。", tone: .neutral)
                if probe.checking { ProgressView("正在检测默认路径…") }
                if let impact {
                    StorageMessage(message: impact.message, tone: impact.tone)
                } else if !samePath, !probe.checking, current != nil || probe.issue != nil {
                    StorageMessage(message: "未能读取默认目录的抽样数据，提交时服务端将重新检测。",
                                   tone: .warn, icon: "exclamationmark.triangle")
                    if let issue = probe.issue ?? current?.errorMessage {
                        Text(StoragePresentation.error(current?.errorCode, issue)).font(.caption)
                    }
                    Button("重新检测默认路径") { probe.detect(scope, workspace: workspace) }.disabled(state.submitting)
                }
                checks.disabled(state.submitting)
                StorageSubmitBlockersView(blockers: storage.blockers, router: workspace.router, requireDiscard: state.needsDiscard,
                                          discard: $state.discard, onNavigate: { dismiss() }).disabled(state.submitting)
                if let issue = state.issue { StorageMessage(message: issue, tone: .danger, icon: "exclamationmark.circle") }
                if let reason { Text(reason).font(.caption).foregroundStyle(VaultColors.textSecondary) }
                Button("恢复默认路径") { Task { await submit(scope) } }
                    .buttonStyle(.borderedProminent).disabled(state.submitting || reason != nil)
                if state.submitting { ProgressView("正在提交…") }
            }
        }
        .onChange(of: workspace.storageStatus.map(scope), initial: true) { _, scope in
            probe.invalidate(clear: true)
            state.nonEmpty = false
            state.mismatch = false
            if let scope { probe.detect(scope, workspace: workspace) }
        }
        .onChange(of: workspace.storageStatus?.blockers.stagedUploadBatches) { old, new in
            if !Set(new ?? []).isSubset(of: Set(old ?? [])) { state.discard = false }
        }
        .onDisappear { probe.invalidate() }
    }

    private func scope(for storage: StorageStatusView) -> StorageProbeScope {
        .init(path: storage.defaultPath, configuredPath: storage.configuredPath, mode: .switchOnly)
    }

    private func confirmations(_ current: StorageProbeView?, impact: StorageSwitchImpact?, storage: StorageStatusView,
                               samePath: Bool) -> StorageConfirmationChecks {
        .init(state: state, nonEmpty: current?.requiresNonEmptyConfirmation == true,
              mismatch: current?.requiresMismatchConfirmation == true || impact?.risky == true
                || (!samePath && impact == nil && storage.mediaFilesCount > 0))
    }

    private func submissionIssue(_ storage: StorageStatusView, checks: StorageConfirmationChecks,
                                 current: StorageProbeView?) -> String? {
        if !workspace.canRequestStorage || workspace.storageOperationActive { return "当前无法恢复默认路径。" }
        if probe.checking || (current == nil && probe.issue == nil) { return "请等待默认路径检测完成。" }
        if storage.blockers.hasActiveTasks { return "请等待现有任务结束。" }
        if (state.needsDiscard || !storage.blockers.stagedUploadBatches.isEmpty) && !state.discard {
            return "请先处理暂存批次或确认放弃。"
        }
        return checks.unconfirmed ? "请勾选所需确认项。" : nil
    }

    private func submit(_ expectedScope: StorageProbeScope) async {
        guard let storage = workspace.storageStatus, scope(for: storage) == expectedScope else { return }
        let current = probe.current(for: expectedScope)
        let impact = current.flatMap { $0.valid ? switchImpact(probe: $0) : nil }
        let checks = confirmations(current, impact: impact, storage: storage, samePath: storage.configuredPath == storage.defaultPath)
        guard submissionIssue(storage, checks: checks, current: current) == nil else { return }
        await state.submit(in: workspace) {
            try await workspace.performStorageSwitch(reset: true) {
                try await workspace.session.api.resetStorageToDefault(.init(
                    confirmNonEmpty: state.nonEmpty, confirmMismatch: state.mismatch, discardStagedUploads: state.discard))
            }
            dismiss()
            onSubmitted()
        }
    }
}

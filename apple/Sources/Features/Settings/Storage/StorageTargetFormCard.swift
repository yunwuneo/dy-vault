import DyVaultCore
import SwiftUI

struct StorageTargetDraft: Identifiable {
    let id = UUID()
    let mode: StorageMigrationMode
    var path = ""
    var recheck = false
}

struct StorageProbeScope: Equatable {
    let path: String
    let configuredPath: String
    let mode: StorageMigrationMode
}

@MainActor @Observable
final class StorageProbeState {
    private(set) var result: StorageProbeView?
    private(set) var scope: StorageProbeScope?
    private(set) var stale = false
    private(set) var issue: String?
    private(set) var checking = false
    private var request: Task<Void, Never>?
    private var revision = 0

    func invalidate(clear: Bool = false) {
        revision += 1
        request?.cancel()
        request = nil
        checking = false
        issue = nil
        if clear { result = nil }
        stale = result != nil
    }

    func detect(_ scope: StorageProbeScope, workspace: VaultWorkspace) {
        guard workspace.canRequestStorage, !checking else { return }
        invalidate()
        let version = revision
        let epoch = workspace.session.authEpoch
        checking = true
        request = Task {
            defer {
                if revision == version { checking = false; request = nil }
            }
            do {
                let result = try await workspace.session.api.probeStorage(.init(path: scope.path))
                guard !Task.isCancelled, revision == version, workspace.canRequestStorage, epoch == workspace.session.authEpoch,
                      workspace.storageStatus?.configuredPath == scope.configuredPath else { return }
                self.result = result
                self.scope = scope
                stale = false
            } catch {
                guard !Task.isCancelled, revision == version else { return }
                workspace.handleStorageAccessError(error)
                issue = vaultErrorMessage(error)
            }
        }
    }

    func current(for scope: StorageProbeScope) -> StorageProbeView? {
        !checking && !stale && self.scope == scope ? result : nil
    }
}

struct StorageTargetFormCard: View {
    let workspace: VaultWorkspace
    let onSubmitted: () -> Void
    let onNavigate: () -> Void
    let draft: StorageTargetDraft
    @State private var path: String
    @State private var mode: StorageMigrationMode
    @State private var probe = StorageProbeState()
    @State private var mounts: StorageMountsResponse?
    @State private var mountsIssue: String?
    @State private var loadingMounts = false
    @State private var selectedMount: String?
    @State private var options = StorageMigrationOptions()
    @State private var discard = false
    @State private var confirm: StorageTargetConfirmation?
    @FocusState private var focused: Bool

    init(workspace: VaultWorkspace, draft: StorageTargetDraft, onSubmitted: @escaping () -> Void,
         onNavigate: @escaping () -> Void) {
        self.workspace = workspace
        self.draft = draft
        self.onSubmitted = onSubmitted
        self.onNavigate = onNavigate
        _path = State(initialValue: draft.path)
        _mode = State(initialValue: draft.mode)
    }

    var body: some View {
        if let storage = workspace.storageStatus {
            content(storage)
                .onChange(of: storage.configuredPath) { probe.invalidate() }
                .onChange(of: storage.health, initial: true) {
                    if storage.health == .offline { setMode(.switchOnly) }
                    if storage.health != .online { options.sourcePolicy = .keepSource }
                }
                .onChange(of: storage.blockers.stagedUploadBatches) { old, new in
                    if !Set(new).isSubset(of: Set(old)) { discard = false }
                }
                .sheet(item: $confirm) { confirmation in
                    StorageMigrationConfirmSheet(workspace: workspace, confirmation: confirmation,
                                                 currentProbe: { currentProbe(confirmation) },
                                                 onSubmitted: onSubmitted, onNavigate: onNavigate)
                }
                .task {
                    await loadMounts()
                    if !Task.isCancelled && draft.recheck && probe.result == nil && !probe.checking { detect() }
                }
                .onDisappear { probe.invalidate() }
        }
    }

    private func content(_ storage: StorageStatusView) -> some View {
        let scope = scope(for: storage)
        let current = probe.current(for: scope)
        let reason = submissionIssue(storage, current: current)
        return VStack(alignment: .leading, spacing: VaultSpacing.md) {
            ConsolePanel(title: "选择目标位置") {
                if let mounts {
                    MountCandidatesGrid(mounts: mounts.mounts, selected: selectedMount, requiredBytes: requiredBytes(storage),
                                        select: selectMount)
                    DockerMountHintView(router: workspace.router, expanded: mounts.mounts.isEmpty)
                        .id(mounts.mounts.isEmpty)
                } else if let mountsIssue {
                    StorageMessage(message: mountsIssue, tone: .warn, icon: "exclamationmark.triangle")
                    Button("重新读取挂载点") { Task { await loadMounts() } }
                    DockerMountHintView(router: workspace.router)
                } else {
                    ProgressView("正在读取挂载点…")
                }
                Divider()
                Text("目标路径").font(.subheadline.weight(.semibold))
                TextField("目标路径", text: Binding(get: { path }, set: setPath), prompt: Text("/mnt/archive/dy-vault"))
                    .font(.body.monospaced())
                    .textFieldStyle(.roundedBorder)
                    .settingsSecretInput()
                    .focused($focused)
                    .onSubmit(detect)
                Text(pathIssue(storage).map(StoragePresentation.pathIssue) ?? "请输入服务器容器内的绝对路径。")
                    .font(.caption)
                    .foregroundStyle(!path.isEmpty && pathIssue(storage) != nil ? VaultColors.warnText : VaultColors.textSecondary)
                Button("检测路径", systemImage: "magnifyingglass", action: detect)
                    .disabled(pathIssue(storage) != nil || probe.checking)
                if probe.checking { ProgressView("正在检测路径…") }
                if let issue = probe.issue { StorageMessage(message: issue, tone: .danger, icon: "exclamationmark.circle") }
            }
            StorageModePickerCard(health: storage.health, probe: current,
                                  mode: Binding(get: { scope.mode }, set: setMode), options: $options)
            if let result = probe.result {
                StoragePathCheckCard(probe: result, input: probe.scope?.path ?? path, mode: scope.mode,
                                     stale: probe.stale || probe.scope != scope)
            }
            StorageSubmitBlockersView(blockers: storage.blockers, router: workspace.router, discard: $discard)
            ConsolePanel(title: "提交存储变更") {
                if let reason { Text(reason).font(.caption).foregroundStyle(VaultColors.textSecondary) }
                Button("继续确认", systemImage: "arrow.right") {
                    guard let live = workspace.storageStatus, live.configuredPath == scope.configuredPath,
                          submissionIssue(live, current: probe.current(for: self.scope(for: live))) == nil,
                          let current, let target = current.path else { return }
                    var effectiveOptions = options
                    if live.health != .online { effectiveOptions.sourcePolicy = .keepSource }
                    confirm = .init(scope: scope, probe: current, target: target, options: effectiveOptions,
                                    discard: discard, stagedIDs: Set(live.blockers.stagedUploadBatches))
                }.buttonStyle(.borderedProminent).disabled(reason != nil)
            }
        }
    }

    private func scope(for storage: StorageStatusView) -> StorageProbeScope {
        .init(path: path, configuredPath: storage.configuredPath, mode: storage.health == .offline ? .switchOnly : mode)
    }

    private func pathIssue(_ storage: StorageStatusView) -> StoragePathIssue? {
        StoragePathValidator.issue(for: path, currentPath: storage.configuredPath, allowedRoots: mounts?.allowedRoots ?? [])
    }

    private func submissionIssue(_ storage: StorageStatusView, current: StorageProbeView?) -> String? {
        if !workspace.canRequestStorage || workspace.storageOperationActive { return "当前无法提交存储变更。" }
        if let issue = pathIssue(storage) { return StoragePresentation.pathIssue(issue) }
        if probe.checking { return "请等待路径检测完成。" }
        guard let current else { return probe.result == nil ? "请先检测路径。" : "请重新检测路径。" }
        guard current.isUsable(for: scope(for: storage).mode) else { return "路径未通过检测，请检查上方结果。" }
        if storage.blockers.hasActiveTasks { return "请等待现有任务结束。" }
        if !storage.blockers.stagedUploadBatches.isEmpty && !discard { return "请先处理暂存批次或确认放弃。" }
        return nil
    }

    private func currentProbe(_ confirmation: StorageTargetConfirmation) -> Bool {
        guard let storage = workspace.storageStatus else { return false }
        let liveScope = scope(for: storage)
        return liveScope == confirmation.scope && probe.current(for: liveScope) == confirmation.probe
    }

    private func setPath(_ value: String) {
        guard value != path else { return }
        probe.invalidate()
        selectedMount = nil
        path = value
    }

    private func setMode(_ value: StorageMigrationMode) {
        guard value != mode else { return }
        probe.invalidate()
        mode = value
    }

    private func selectMount(_ mount: StorageMountCandidateView) {
        probe.invalidate(clear: true)
        selectedMount = mount.path
        path = StoragePathValidator.normalized(mount.path + "/dy-vault")
        focused = true
    }

    private func detect() {
        guard let storage = workspace.storageStatus, pathIssue(storage) == nil else { return }
        probe.detect(scope(for: storage), workspace: workspace)
    }

    private func requiredBytes(_ storage: StorageStatusView) -> Double? {
        guard scope(for: storage).mode == .migrate, let settings = workspace.settings else { return nil }
        return ceil(Double(storage.mediaTotalBytes) * 1.05) + Double(settings.minFreeDiskMB) * 1_048_576
    }

    private func loadMounts() async {
        guard workspace.canRequestStorage, !loadingMounts else { return }
        loadingMounts = true
        mountsIssue = nil
        defer { loadingMounts = false }
        do {
            let result = try await workspace.session.api.storageMounts()
            guard !Task.isCancelled else { return }
            mounts = result
        } catch {
            guard !Task.isCancelled else { return }
            workspace.handleStorageAccessError(error)
            mountsIssue = vaultErrorMessage(error)
        }
    }
}

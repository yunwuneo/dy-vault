import DyVaultCore
import SwiftUI

struct StorageMigrationProgressCard: View {
    let workspace: VaultWorkspace
    let detail: StorageMigrationDetailView
    @State private var confirmCancel = false
    @State private var highWaterMark = 0

    private var migration: StorageMigrationView { detail.summary }
    private var progress: StorageMigrationProgress? { workspace.session.migrationProgress.progress(for: detail.id) }
    private var stage: StorageMigrationStage? {
        if migration.status == .switching || migration.currentStage == .switching || progress?.event.currentStage == .switching {
            return .switching
        }
        return progress?.event.currentStage ?? migration.currentStage
    }
    private var stopping: Bool { workspace.session.migrationProgress.isCancellationRequested(migration) }
    private var cancellable: Bool { !stopping && stage != .switching && migration.status == .running && workspace.canRequestStorage }
    private var steps: [String] {
        if migration.mode == .switchOnly { return ["预检", "切换路径", "完成"] }
        return ["预检", "复制与校验", "切换路径", migration.sourcePolicy == .deleteSource ? "清理旧文件" : "完成"]
    }
    private var stepIndex: Int {
        switch stage {
        case .copying: 1
        case .switching: migration.mode == .switchOnly ? 1 : 2
        default: 0
        }
    }
    private var percent: Int? { StorageProgressMath.migrationPercent(migration, live: progress?.event) }

    var body: some View {
        let status = StoragePresentation.operation(migration, workspace: workspace)
        ConsolePanel(title: "迁移进度 #\(detail.id)") {
            VaultFlowLayout(spacing: 12) {
                StatusBadge(status, pulse: status.tone == .progress)
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    if let started = migration.startedAt {
                        Text("已用时 \(StoragePresentation.duration(context.date.timeIntervalSince(started)))")
                            .vaultNumber(.subheadline)
                    }
                }
            }
            StorageRouteCard(source: detail.sourcePath, target: detail.targetPath, compact: true)
            VaultWorkflowSteps(titles: steps, current: stepIndex, active: !stopping)
            if stage == .copying {
                copyProgress
            } else {
                Text(StoragePresentation.stage(stage)).font(.subheadline).foregroundStyle(VaultColors.textSecondary)
            }
            Button(stopping ? "正在停止…" : "取消迁移", systemImage: "stop.circle") { confirmCancel = true }
                .disabled(!cancellable)
            if stage == .switching {
                Text("正在提交媒体库路径变更，此阶段无法取消。").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
        }
        .onChange(of: percent, initial: true) { if let percent { highWaterMark = max(highWaterMark, percent) } }
        .confirmationDialog("取消当前迁移？", isPresented: $confirmCancel, titleVisibility: .visible) {
            Button("确认取消迁移", role: .destructive) { Task { await cancel() } }.disabled(!cancellable)
            Button("继续迁移", role: .cancel) {}
        } message: {
            Text(stage == .switching ? "正在切换媒体库路径，此阶段无法取消。" : "切换前取消会保留当前媒体库路径。")
        }
    }

    private var copyProgress: some View {
        let live = progress?.event
        let processed = max(migration.worksProcessed, live?.worksProcessed ?? 0)
        let copied = max(migration.bytesCopied, live?.bytesCopied ?? 0)
        let skipped = max(migration.bytesSkipped, live?.bytesSkipped ?? 0)
        let total = max(migration.bytesTotal, live?.bytesTotal ?? 0)
        return VStack(alignment: .leading, spacing: 9) {
            if let percent {
                let displayed = max(highWaterMark, percent)
                ProgressView(value: Double(displayed), total: 100) {
                    Text("复制与校验 · \(displayed)%")
                }.accessibilityValue("\(displayed)%")
            } else {
                ProgressView("复制与校验")
            }
            VaultFlowLayout(spacing: 12) {
                Text("已复制 \(VaultFormat.bytes(copied)) / \(VaultFormat.bytes(total))")
                if skipped > 0 { Text("已跳过 \(VaultFormat.bytes(skipped))") }
                if let rate = progress?.bytesPerSec, rate > 0, let value = Int64(exactly: rate.rounded(.down)) {
                    Text("\(VaultFormat.bytes(value))/s")
                }
                if let eta = progress?.etaSeconds {
                    Text("预计剩余 \(StoragePresentation.duration(Double(eta)))")
                }
                Text("作品 \(processed.formatted()) / \(migration.worksTotal.formatted())")
            }
            .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            let copiedFiles = max(migration.filesCopied, live?.filesCopied ?? 0)
            let skippedFiles = max(migration.filesSkipped, live?.filesSkipped ?? 0)
            let failedFiles = max(migration.filesFailed, live?.filesFailed ?? 0)
            let totalFiles = max(migration.filesTotal, live?.filesTotal ?? 0)
            VaultFlowLayout(spacing: 8) {
                count("已迁移文件", copiedFiles, .ok)
                count("已跳过文件", skippedFiles, .neutral)
                count("失败文件", failedFiles, failedFiles > 0 ? .danger : .neutral)
                count("剩余文件", max(0, totalFiles - copiedFiles - skippedFiles - failedFiles), .neutral)
            }
        }
    }

    private func count(_ title: String, _ value: Int64, _ tone: StatusTone) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.caption)
            Text(value.formatted()).vaultNumber(.subheadline.weight(.semibold))
        }
        .foregroundStyle(tone.text)
        .padding(8)
        .vaultCard(radius: VaultRadius.sm)
        .accessibilityElement(children: .combine)
    }

    private func cancel() async {
        guard cancellable, workspace.storageStatus?.activeMigration?.id == detail.id else { return }
        await cancelStorageOperation(migration, workspace: workspace)
    }
}

@MainActor
func cancelStorageOperation(_ migration: StorageMigrationView, workspace: VaultWorkspace) async {
    guard workspace.canRequestStorage, let active = workspace.storageStatus?.activeMigration?.summary,
          active.id == migration.id, active.createdAt == migration.createdAt else { return }
    let store = workspace.session.migrationProgress
    if migration.cleanupStatus == .running {
        guard active.cleanupStatus == .running, active.cleanupStartedAtRaw == migration.cleanupStartedAtRaw else { return }
    } else {
        guard active.status == .running, active.startedAtRaw == migration.startedAtRaw,
              active.currentStage != .switching, store.progress(for: active.id)?.event.currentStage != .switching else { return }
    }
    guard !store.isCancellationRequested(active) else { return }
    store.setCancellationPending(active, pending: true)
    defer { store.setCancellationPending(active, pending: false) }
    do {
        let result = try await workspace.session.api.cancelStorageMigration(migration.id)
        store.rememberCancellation(result.summary)
        await workspace.didChangeStorageMigration(result)
    } catch {
        workspace.handleStorageAccessError(error)
        workspace.router.notify(vaultErrorMessage(error), tone: .danger)
        await workspace.refreshStorage()
    }
}

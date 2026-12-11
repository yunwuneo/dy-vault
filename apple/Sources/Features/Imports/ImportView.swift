import DyVaultCore
import SwiftUI

struct ImportView: View {
    let workspace: VaultWorkspace
    @State private var model: ImportWorkbench

    init(workspace: VaultWorkspace) {
        self.workspace = workspace
        _model = State(initialValue: ImportWorkbench(workspace: workspace))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                GlobalBannersView(workspace: workspace)
                header
                if let pause = workspace.writePause {
                    VaultNotice(status: .init(pause.message, .warn, "externaldrive.badge.exclamationmark")) {
                        Button("存储与迁移") { workspace.router.openSettings(.storage(.overview)) }
                    }
                }
                VaultWorkflowSteps(titles: ["选择来源", "预检审阅", "导入与结果"],
                                   current: model.step, finished: model.batch?.status == .succeeded,
                                   active: model.uploading || model.batch?.status.isActive == true)
                    .padding(12).vaultCard()
                if let issue = model.issue { VaultNotice(issue, tone: .danger, icon: "exclamationmark.circle") }
                stage
                ImportHistoryPanel(model: model)
            }
            .padding(16)
            .frame(maxWidth: 1040)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .refreshable { await model.refresh() }
        .scrollEdgeEffectStyle(.soft, for: .bottom)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if let batch = model.batch, batch.status == .previewReady {
                ImportReviewFooter(model: model, batch: batch)
                    .padding(.horizontal, 16).padding(.vertical, 6)
                    .frame(maxWidth: 1040)
            }
        }
        .onChange(of: workspace.router.importPreset, initial: true) { _, preset in
            guard let preset, !model.busy, !model.uploading else { return }
            model.newImport()
            model.target = .init(preset: preset)
            workspace.router.importPreset = nil
        }
        .task { await model.refresh() }
        .task { await model.observeEvents() }
        .task(id: model.batch?.status.isActive == true ? model.batch?.id : nil) {
            while let batch = model.batch, batch.status.isActive, !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(5)) } catch { return }
                await model.refreshBatch(batch.id)
            }
        }
        .onDisappear { model.cancelUploadIfNeeded() }
        .onChange(of: workspace.authorized) { _, authorized in
            if !authorized {
                model.confirmation = nil
                model.cancelUploadIfNeeded()
            }
        }
        .alert(item: $model.confirmation) { prompt in
            Alert(title: Text(prompt.title), message: Text(prompt.message),
                  primaryButton: .destructive(Text(prompt.button), action: prompt.action),
                  secondaryButton: .cancel())
        }
    }

    private var header: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top) { heading; Spacer(); disk }
            VStack(alignment: .leading, spacing: 5) { heading; disk }
        }
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("本地导入").font(.title2.bold())
            Text("上传文件或扫描挂载目录导入作品").font(.subheadline).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var disk: some View {
        if !workspace.storageOffline, let free = workspace.storageStatus?.libraryDisk.freeBytes ?? workspace.stats?.libraryFreeBytes {
            Label("/library 剩余 \(VaultFormat.bytes(free))", systemImage: "internaldrive")
                .vaultNumber(.caption).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var stage: some View {
        if model.uploading {
            uploadProgress
        } else if let batch = model.batch {
            switch batch.status {
            case .uploading: stagedUpload(batch)
            case .scanning: scanning(batch)
            case .previewReady: ImportReviewStepView(model: model, batch: batch).id(batch.id)
            default: ImportResultStepView(model: model, batch: batch).id(batch.id)
            }
        } else if let config = model.config {
            ImportSourceStepView(model: model, config: config)
        } else if model.issue != nil {
            Button("重新读取导入配置") { Task { await model.refresh() } }.buttonStyle(.bordered)
        } else {
            ProgressView("正在读取导入配置").padding()
        }
    }

    private var uploadProgress: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.uploadCanceled ? "正在取消上传" : "正在上传文件").font(.headline)
            if model.uploadTotalBytes > 0 {
                let fraction = VaultFormat.ratio(model.uploadBytes, model.uploadTotalBytes)
                ProgressView(value: fraction) { Text(fraction.formatted(.percent)).vaultNumber(.caption) }
            } else { ProgressView().progressViewStyle(.linear) }
            Text("\(VaultFormat.bytes(model.uploadBytes)) / \(VaultFormat.bytes(model.uploadTotalBytes)) · 已接收 \(model.receivedFiles.formatted()) 个文件")
                .vaultNumber(.caption)
            if model.uploadRate > 0 { Text("\(VaultFormat.bytes(model.uploadRate))/秒").vaultNumber(.caption) }
            Button("取消上传", role: .destructive) { model.askToCancelUpload() }
                .buttonStyle(.bordered).disabled(model.uploadCanceled)
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }

    private func stagedUpload(_ batch: ImportBatchView) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("已暂存的上传 · #\(batch.id)", systemImage: "tray.full").font(.headline)
            Text("服务器已接收 \(batch.uploadedFiles.formatted()) 个文件 · \(VaultFormat.bytes(batch.uploadedBytes))")
                .vaultNumber(.subheadline)
            HStack {
                Button("识别已接收的文件") { model.scanStaged(batch.id) }
                    .buttonStyle(.borderedProminent).disabled(batch.uploadedFiles == 0 || model.writesDisabled)
                Button("取消上传", role: .destructive) { model.askToCancel(batch) }.buttonStyle(.bordered)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard().disabled(model.busy)
    }

    private func scanning(_ batch: ImportBatchView) -> some View {
        let progress = workspace.session.importProgress.progress(for: batch.id)
        var entries = batch.scannedEntries
        var files = batch.scannedFiles
        var ignored = batch.ignoredFiles
        if let progress, case .scanning(let liveEntries, let liveFiles, let liveIgnored) = progress.phase {
            entries = max(entries, liveEntries)
            files = max(files, liveFiles)
            ignored = max(ignored, liveIgnored ?? 0)
        }
        return VStack(alignment: .leading, spacing: 8) {
            Label("正在扫描并识别 · #\(batch.id)", systemImage: "folder.badge.magnifyingglass").font(.headline)
            ProgressView().progressViewStyle(.linear)
            Text("扫描 \(entries.formatted()) 项 · 识别 \(files.formatted()) 个文件 · 忽略 \(ignored.formatted()) 个")
                .vaultNumber(.caption)
            if let stage = progress?.currentStage ?? batch.currentStage { Text(importStageTitle(stage)).font(.caption) }
            if let label = progress?.currentLabel ?? batch.currentLabel {
                Text(label).font(.caption.monospaced()).lineLimit(2).privacySensitive()
            }
            Button("取消扫描", role: .destructive) { model.askToCancel(batch) }.buttonStyle(.bordered).disabled(model.busy)
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }
}

@MainActor @Observable
final class ImportWorkbench {
    let workspace: VaultWorkspace
    var config: ImportConfigView?
    private(set) var batch: ImportBatchView?
    var issue: String?
    var confirmation: ImportConfirmation?
    var busy = false
    var attachDuplicate = false
    var attachCreatorOnDuplicate = true
    var target: ImportTargetDraft
    var historyRevision = 0
    var selectedNew: Int64?
    var selectedMerge: Int64?
    var selectedDuplicates: Int64?
    var needsReviewRefresh = 0

    private(set) var uploading = false
    private(set) var uploadCanceled = false
    private(set) var uploadTotalBytes: Int64 = 0
    private(set) var uploadBytes: Int64 = 0
    private(set) var uploadRate: Int64 = 0
    private(set) var receivedFiles: Int64 = 0
    private var uploadTask: Task<Void, Never>?
    private var stagedID: RecordID?
    private var uploadToken: UUID?
    private var lastUploadSample: (date: Date, bytes: Int64)?
    private var eventBatches: [RecordID: ImportBatchView] = [:]

    init(workspace: VaultWorkspace) {
        self.workspace = workspace
        self.target = .init(accountID: workspace.session.selectedAccountID)
    }

    var writesDisabled: Bool { busy || uploading || workspace.writePause != nil }


    var api: APIClient { workspace.session.api }
    var step: Int {
        switch batch?.status {
        case .previewReady: 1
        case nil, .uploading, .scanning: 0
        default: 2
        }
    }

    func refresh() async {
        issue = nil
        do {
            let config = try await api.importConfig()
            guard !Task.isCancelled else { return }
            self.config = config
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
        if let batch { await refreshBatch(batch.id) }
        historyRevision += 1
    }

    func refreshBatch(_ id: RecordID) async {
        do {
            let value = try await api.importBatch(id)
            guard !Task.isCancelled, batch?.id == id else { return }
            apply(value)
        } catch {
            if !Task.isCancelled, batch?.id == id { issue = vaultErrorMessage(error) }
        }
    }

    func observeEvents() async {
        let updates = await workspace.session.sse.updates()
        for await update in updates {
            guard !Task.isCancelled else { return }
            switch update {
            case .event(.importUpdated(let value)):
                if busy || uploading, eventBatches[value.id].map({ $0.updatedAt <= value.updatedAt }) ?? true {
                    eventBatches[value.id] = value
                }
                if batch?.id == value.id {
                    let wasReviewing = batch?.status == .previewReady
                    apply(value)
                    if wasReviewing, value.status == .previewReady, !busy { needsReviewRefresh += 1 }
                }
                if !uploading || value.status != .uploading { historyRevision += 1 }
            case .resync:
                if let previous = batch {
                    await refreshBatch(previous.id)
                    if let batch, batch.id == previous.id,
                       previous.status == .previewReady, batch.status == .previewReady, batch != previous, !busy {
                        needsReviewRefresh += 1
                    }
                }
                historyRevision += 1
            default:
                break
            }
        }
    }

    func open(_ id: RecordID) {
        run {
            let value = try await self.api.importBatch(id)
            self.activate(value)
        }
    }

    func startScan(_ input: ImportScanInput) {
        runWrite {
            let value = try await self.api.createImportScan(input)
            self.activate(value)
        }
    }

    func scanStaged(_ id: RecordID) {
        runWrite { self.apply(try await self.api.scanImportUpload(id)) }
    }

    func newImport() {
        guard !busy, !uploading else { return }
        batch = nil
        issue = nil
        attachDuplicate = false
        attachCreatorOnDuplicate = true
        selectedNew = nil
        selectedMerge = nil
        selectedDuplicates = nil
        historyRevision += 1
    }

    func askToCancel(_ batch: ImportBatchView) {
        let button = switch batch.status {
        case .uploading: "取消上传"
        case .scanning: "取消扫描"
        case .previewReady: "丢弃批次"
        default: "取消导入"
        }
        confirmation = .init(title: "\(button)？",
                             message: batch.status == .running
                                ? "待处理的条目将停止导入。已归档的作品和媒体会保留。"
                                : "批次 #\(batch.id) 将停止处理。",
                             button: button) {
            self.run { self.apply(try await self.api.cancelImportBatch(batch.id)) }
        }
    }

    func askToDelete(_ batch: ImportBatchView) {
        confirmation = .init(title: "删除批次记录？",
                             message: "批次 #\(batch.id) 的记录和暂存文件将删除。已归档的作品和媒体会保留。",
                             button: "删除记录") {
            self.runWrite {
                try await self.api.deleteImportBatch(batch.id)
                if self.batch?.id == batch.id { self.batch = nil }
            }
        }
    }

    func askToRescan(_ batch: ImportBatchView) {
        confirmation = .init(title: "重新扫描目录？", message: "当前预检和已保存的修正将由新批次取代。",
                             button: "重新扫描") {
            self.runWrite {
                let cancelled = try await self.api.cancelImportBatch(batch.id)
                self.apply(cancelled)
                let result = try await self.api.createImportScan(
                    .init(subpath: batch.sourceSubpath ?? "", recursive: batch.recursive, note: batch.note,
                          options: .init(targetMode: batch.targetMode, targetAccountID: batch.targetAccountID,
                                         creatorStrategy: batch.creatorStrategy, defaultCreatorID: batch.defaultCreatorID,
                                         defaultCreatorName: batch.defaultCreatorName))
                )
                self.activate(result)
            }
        }
    }

    func commit(_ id: RecordID) {
        runWrite {
            let creatorMode = self.batch?.targetMode == .creator
            let value = try await self.api.commitImportBatch(
                id, .init(attachRelationOnDuplicate: !creatorMode && self.attachDuplicate && self.selectedDuplicates != 0,
                          attachCreatorOnDuplicate: creatorMode ? self.attachCreatorOnDuplicate : nil)
            )
            self.apply(value)
        }
    }

    func runWrite(_ action: @escaping () async throws -> Void) {
        guard workspace.writePause == nil else { issue = workspace.writePause?.message; return }
        run(action)
    }

    func remap(_ id: RecordID, _ input: ImportCreatorRemap) async throws {
        guard !writesDisabled else {
            throw DyVaultError.clientValidation(workspace.writePause?.message ?? "批次正在处理")
        }
        busy = true
        defer {
            busy = false
            eventBatches.removeAll()
            historyRevision += 1
        }
        apply(try await api.remapImportCreatorGroup(id, input))
        needsReviewRefresh += 1
    }

    func run(_ action: @escaping () async throws -> Void) {
        guard !busy, !uploading else { return }
        busy = true
        issue = nil
        Task {
            defer {
                busy = false
                eventBatches.removeAll()
                historyRevision += 1
            }
            do { try await action() }
            catch { issue = vaultErrorMessage(error) }
        }
    }

    func apply(_ value: ImportBatchView) {
        guard batch?.id == value.id else { return }
        let next = eventBatches[value.id].flatMap { $0.updatedAt >= value.updatedAt ? $0 : nil } ?? value
        if let batch, next.updatedAt < batch.updatedAt || batch.status.isTerminal && !next.status.isTerminal { return }
        batch = next
    }

    private func activate(_ value: ImportBatchView) {
        batch = eventBatches[value.id].flatMap { $0.updatedAt >= value.updatedAt ? $0 : nil } ?? value
        attachDuplicate = false
        attachCreatorOnDuplicate = true
        selectedNew = nil
        selectedMerge = nil
        selectedDuplicates = nil
    }

    func startUpload(_ selection: [ImportLocalFile], note: String?, options: ImportCreatorOptions) {
        guard let config, !writesDisabled, !selection.isEmpty else { return }
        uploading = true
        uploadCanceled = false
        issue = nil
        uploadBytes = 0
        uploadRate = 0
        receivedFiles = 0
        lastUploadSample = nil
        uploadTotalBytes = selection.reduce(0) { $0 + $1.bytes }
        let token = UUID()
        uploadToken = token
        workspace.router.isImportUploading = true
        workspace.router.cancelUpload = { [weak self] in
            guard let self else { return }
            self.cancelUploadIfNeeded()
            await self.uploadTask?.value
        }
        uploadTask = Task {
            defer {
                withExtendedLifetime(selection) {}
                workspace.router.cancelUpload = nil
                workspace.router.isImportUploading = false
                uploading = false
                uploadTask = nil
                uploadToken = nil
                stagedID = nil
                eventBatches.removeAll()
                historyRevision += 1
            }
            do {
                let staged = try await api.createImportUpload(.init(note: note, options: options))
                stagedID = staged.id
                activate(staged)
                if uploadCanceled { throw CancellationError() }
                let builder = MultipartFileBuilder(temporaryDirectory: workspace.session.temporary,
                                                   serverID: workspace.session.profile.id, limits: .init(config: config))
                _ = try await api.uploadImportFiles(staged.id, files: selection.map(\.upload), builder: builder,
                                                   didSendBytes: { bytes in
                    Task { @MainActor in self.updateUpload(bytes, token: token) }
                }, didUploadChunk: { result in
                    await self.acceptedChunk(result, token: token)
                })
                try Task.checkCancellation()
                if let pause = workspace.writePause { throw DyVaultError.clientValidation(pause.message) }
                let scanning = try await api.scanImportUpload(staged.id)
                if uploadCanceled { throw CancellationError() }
                apply(scanning)
            } catch {
                let canceled = uploadCanceled || Task.isCancelled
                if !canceled { issue = vaultErrorMessage(error) }
                if let id = stagedID {
                    if canceled {
                        // This cleanup must use a fresh task because the transfer's task may be cancelled.
                        let cleanup = Task { try await api.cancelImportBatch(id) }
                        do { apply(try await cleanup.value) }
                        catch {
                            issue = "无法清理暂存批次 #\(id)：\(vaultErrorMessage(error))"
                            workspace.router.notify(issue ?? "", tone: .danger)
                        }
                    }
                    let snapshot = Task { await refreshBatch(id) }
                    await snapshot.value
                }
            }
        }
    }

    func askToCancelUpload() {
        confirmation = .init(title: "取消上传？", message: "已接收的文件将从服务器暂存区清理。",
                             button: "取消上传", action: cancelUploadIfNeeded)
    }

    func cancelUploadIfNeeded() {
        guard uploading, !uploadCanceled else { return }
        uploadCanceled = true
        // Allow admission to return the server ID before cancelling the transfer.
        if stagedID != nil { uploadTask?.cancel() }
    }

    private func acceptedChunk(_ result: ImportUploadFilesView, token: UUID) {
        guard uploadToken == token else { return }
        receivedFiles = result.uploadedFiles
        updateUpload(result.uploadedBytes, token: token)
    }

    private func updateUpload(_ bytes: Int64, token: UUID) {
        guard uploadToken == token, !uploadCanceled, bytes > uploadBytes else { return }
        uploadBytes = min(bytes, uploadTotalBytes)
        let now = Date.now
        if let sample = lastUploadSample {
            let elapsed = now.timeIntervalSince(sample.date)
            guard elapsed >= 0.25 else { return }
            uploadRate = Int64(exactly: (Double(uploadBytes - sample.bytes) / elapsed).rounded(.down)) ?? 0
        }
        lastUploadSample = (now, uploadBytes)
    }
}

struct ImportConfirmation: Identifiable {
    let id = UUID()
    let title: String
    let message: String
    let button: String
    let action: () -> Void
}

extension ImportStatus {
    var isActive: Bool { self == .scanning || self == .queued || self == .running }
    var isTerminal: Bool { !isActive && self != .previewReady && self != .uploading }

    var importPresentation: StatusPresentation {
        switch self {
        case .uploading: .init("已暂存", .progress, "tray.full")
        case .scanning: .init("识别中", .progress, "magnifyingglass")
        case .previewReady: .init("待确认", .warn, "checklist")
        case .queued: .init("已入队", .neutral, "clock")
        case .running: .init("导入中", .progress, "square.and.arrow.down")
        case .succeeded: .init("已完成", .ok, "checkmark.circle")
        case .partialSucceeded: .init("部分完成", .warn, "exclamationmark.circle")
        case .failed: .init("失败", .danger, "exclamationmark.circle")
        case .canceled: .init("已取消", .neutral, "xmark.circle")
        case .expired: .init("已过期", .neutral, "clock.badge.xmark")
        }
    }
}

func importStageTitle(_ stage: String) -> String {
    switch stage {
    case "scanning": "扫描文件"
    case "grouping": "配对源文件"
    case "planning", "matching", "previewing": "识别作品与匹配归档"
    case "importing": "归档所选作品"
    case "queued": "等待执行"
    default: Redactor.redact(stage)
    }
}

import DyVaultCore
import SwiftUI

struct ImportResultStepView: View {
    let model: ImportWorkbench
    let batch: ImportBatchView
    @State private var failuresOnly = false
    @State private var page: Int32 = 1
    @State private var items: Page<ImportItemView>?
    @State private var loading = true
    @State private var issue: String?
    @State private var revision = 0
    private let pageSize = 25

    private var progress: ImportProgressEvent? {
        model.workspace.session.importProgress.progress(for: batch.id)
    }

    private var results: ImportResultCounts { .init(batch: batch, progress: progress) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            summary
            if batch.status.isTerminal && batch.targetMode == .creator && !batch.committedCreators.isEmpty {
                ImportCreatorResultsCard(workspace: model.workspace, creators: batch.committedCreators)
            }
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("结果明细").font(.headline)
                    Spacer()
                    Toggle("仅看失败", isOn: $failuresOnly).toggleStyle(.switch)
                }
                if let issue {
                    VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                        Button("重试") { revision += 1 }
                    }
                }
                if let items {
                    if items.items.isEmpty {
                        Text(failuresOnly ? "没有失败条目" : "暂无结果条目").font(.subheadline).foregroundStyle(.secondary)
                    }
                    LazyVStack(spacing: 6) {
                        ForEach(items.items) { item in resultRow(item) }
                    }
                    ImportPagination(page: $page, pageSize: pageSize, total: items.total, loading: loading)
                } else if loading { ProgressView("正在读取结果") }
            }
        }
        .onChange(of: failuresOnly) { page = 1 }
        .task(id: ResultRequest(page: page, failuresOnly: failuresOnly, status: batch.status, revision: revision)) {
            repeat {
                await load()
                guard batch.status.isActive else { return }
                do { try await Task.sleep(for: .seconds(4)) } catch { return }
            } while !Task.isCancelled
        }
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Text("导入批次 #\(batch.id)").vaultNumber(.headline)
                Spacer()
                StatusBadge(batch.status.importPresentation)
            }
            Text(batch.sourceTitle).font(.caption.monospaced()).privacySensitive()
            if let note = batch.note { Text(note).font(.caption).privacySensitive() }
            if batch.itemsSelected > 0 || batch.status.isActive {
                ProgressView(value: VaultFormat.ratio(results.processed, batch.itemsSelected))
                    .accessibilityLabel("作品导入进度")
                Text("\(results.processed.formatted()) / \(batch.itemsSelected.formatted()) 项 · \(VaultFormat.bytes(results.copied)) / \(VaultFormat.bytes(batch.bytesTotal))")
                    .vaultNumber(.caption)
            }
            if let started = batch.startedAt {
                if batch.status.isActive {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text("已用时 \(VaultFormat.mediaTime(context.date.timeIntervalSince(started)))").vaultNumber(.caption)
                    }
                } else if let finished = batch.finishedAt {
                    Text("耗时 \(VaultFormat.mediaTime(finished.timeIntervalSince(started)))").vaultNumber(.caption)
                }
            }
            if batch.status.isActive, let label = progress?.currentLabel ?? batch.currentLabel {
                Text(label).font(.caption.monospaced()).lineLimit(1).privacySensitive()
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 74), alignment: .leading)], alignment: .leading, spacing: 8) {
                metric("新建成功", results.imported, tone: VaultColors.okText)
                metric("合并补全", results.merged, tone: VaultColors.accentText)
                metric("重复/跳过", results.skipped, tone: VaultColors.textSecondary)
                metric("失败", results.failed, tone: results.failed > 0 ? VaultColors.dangerText : VaultColors.textSecondary)
            }
            ImportDiagnostics(code: batch.errorCode, message: batch.errorMessage, warnings: batch.warnings)
            if batch.status.isActive {
                HStack {
                    Button("后台继续") { model.newImport() }.buttonStyle(.bordered)
                    Button("取消导入", role: .destructive) { model.askToCancel(batch) }.buttonStyle(.bordered)
                }.disabled(model.busy)
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack { finishedActions }.fixedSize(horizontal: true, vertical: false)
                    VStack(alignment: .leading, spacing: 8) { finishedActions }
                }.disabled(model.busy)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }

    @ViewBuilder private var finishedActions: some View {
        Button("开始新导入", systemImage: "plus") { model.newImport() }.buttonStyle(.borderedProminent)
        if batch.itemsImported > 0 || batch.itemsMerged > 0 {
            Button("作品库中的本地导入", systemImage: "arrow.right") {
                model.workspace.chooseAccount(nil)
                model.workspace.router.openLibrary(source: .localImport)
            }.buttonStyle(.borderless)
        }
        Button("删除批次记录", systemImage: "trash", role: .destructive) { model.askToDelete(batch) }
            .buttonStyle(.borderless).disabled(model.writesDisabled)
    }

    private func metric(_ title: String, _ value: Int64, tone: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(value.formatted()).vaultNumber(.title3.bold()).foregroundStyle(tone)
            Text(title).font(.caption).foregroundStyle(.secondary)
        }.accessibilityElement(children: .combine)
    }

    private func resultRow(_ item: ImportItemView) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                if let workID = item.committedWorkID {
                    Button(item.importTitle, systemImage: "arrow.up.right.square") { model.workspace.router.showWork(workID) }
                        .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
                } else {
                    Text(item.importTitle).font(.subheadline.weight(.semibold))
                }
                Spacer(minLength: 5)
                StatusBadge(item.commitStatus.importPresentation)
            }
            Text(item.reviewSubtitle).vaultNumber(.caption).foregroundStyle(.secondary)
            ImportDiagnostics(code: item.errorCode, message: item.errorMessage, warnings: item.warnings)
        }.padding(9).vaultCard(radius: 10)
    }

    private func load() async {
        let requestedPage = page
        let requestedFailures = failuresOnly
        if items == nil || items?.page != requestedPage { loading = true }
        do {
            let result = try await model.api.importItems(
                batch.id, commitStatus: requestedFailures ? .failed : nil, selected: true,
                page: requestedPage, pageSize: pageSize
            )
            guard !Task.isCancelled, requestedPage == page, requestedFailures == failuresOnly else { return }
            items = result
            issue = nil
            loading = false
        } catch {
            guard !Task.isCancelled else { return }
            issue = vaultErrorMessage(error)
            loading = false
        }
    }

    private struct ResultRequest: Equatable {
        let page: Int32
        let failuresOnly: Bool
        let status: ImportStatus
        let revision: Int
    }
}

private struct ImportResultCounts {
    var processed: Int64
    var imported: Int64
    var merged: Int64
    var skipped: Int64
    var failed: Int64
    var copied: Int64

    init(batch: ImportBatchView, progress: ImportProgressEvent?) {
        processed = batch.itemsProcessed
        imported = batch.itemsImported
        merged = batch.itemsMerged
        skipped = batch.itemsSkipped
        failed = batch.itemsFailed
        copied = batch.bytesCopied
        if batch.status == .running || batch.status == .queued,
           let progress, case .running(let liveProcessed, let liveImported, let liveMerged, let liveSkipped, let liveFailed, let liveCopied) = progress.phase {
            processed = max(processed, liveProcessed)
            imported = max(imported, liveImported)
            merged = max(merged, liveMerged)
            skipped = max(skipped, liveSkipped)
            failed = max(failed, liveFailed)
            copied = max(copied, liveCopied)
        }
    }
}

private extension ImportCommitStatus {
    var importPresentation: StatusPresentation {
        switch self {
        case .pending: .init("待处理", .neutral, "clock")
        case .running: .init("处理中", .progress, "hourglass")
        case .imported: .init("已导入", .ok, "checkmark.circle")
        case .merged: .init("已合并", .ok, "arrow.triangle.merge")
        case .skipped: .init("已跳过", .neutral, "equal.circle")
        case .failed: .init("失败", .danger, "exclamationmark.circle")
        case .canceled: .init("已取消", .neutral, "xmark.circle")
        }
    }
}

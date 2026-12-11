import DyVaultCore
import SwiftUI

struct ImportHistoryPanel: View {
    let model: ImportWorkbench
    @State private var expanded = true
    @State private var page: Int32 = 1
    @State private var records: Page<ImportBatchView>?
    @State private var issue: String?
    @State private var loading = false
    @State private var revision = 0
    private let size = 12

    var body: some View {
        DisclosureGroup("最近导入批次", isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: 7) {
                if let issue {
                    VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                        Button("重试") { revision += 1 }
                    }
                }
                if let records {
                    if records.items.isEmpty { Text("暂无导入批次").font(.caption).foregroundStyle(.secondary) }
                    ForEach(records.items) { batch in historyRow(batch) }
                    ImportPagination(page: $page, pageSize: size, total: records.total, loading: loading)
                } else if loading { ProgressView("正在读取历史批次") }
            }.padding(.top, 8)
        }
        .padding(12)
        .vaultCard()
        .onChange(of: model.uploading || model.batch.map { !$0.status.isTerminal } == true, initial: true) { _, working in
            expanded = !working
        }
        .task(id: Request(expanded: expanded, page: page, revision: revision + model.historyRevision)) {
            if expanded { await load() }
        }
    }

    private func historyRow(_ batch: ImportBatchView) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Button {
                model.open(batch.id)
            } label: {
                VStack(alignment: .leading, spacing: 4) {
                    Text("#\(batch.id) · \(batch.sourceTitle)").vaultNumber(.subheadline.weight(.semibold)).privacySensitive()
                    if let note = batch.note { Text(note).font(.caption).lineLimit(1).privacySensitive() }
                    Text(batch.status.isTerminal
                         ? "新建 \(batch.itemsImported) · 合并 \(batch.itemsMerged) · 跳过 \(batch.itemsSkipped) · 失败 \(batch.itemsFailed)"
                         : "已识别 \(batch.itemsTotal) 项 · 已选 \(batch.itemsSelected) 项")
                        .vaultNumber(.caption2).foregroundStyle(.secondary)
                    Text(batch.createdAt.formatted(date: .abbreviated, time: .shortened))
                        .vaultNumber(.caption2).foregroundStyle(.secondary)
                }.frame(maxWidth: .infinity, alignment: .leading).contentShape(.rect)
            }.buttonStyle(.plain).disabled(model.busy || model.uploading)
            VStack(alignment: .trailing, spacing: 4) {
                StatusBadge(batch.status.importPresentation)
                if batch.status.isTerminal || batch.status == .previewReady || batch.status == .uploading {
                    Button("删除批次 #\(batch.id)", systemImage: "trash", role: .destructive) { model.askToDelete(batch) }
                        .labelStyle(.iconOnly).buttonStyle(.borderless).disabled(model.busy || model.uploading).vaultHitTarget()
                }
            }
        }.padding(8).vaultCard(radius: 9, fill: VaultColors.surfaceSubtle)
    }

    private func load() async {
        let requestedPage = page
        loading = true
        do {
            let value = try await model.api.importBatches(page: requestedPage, pageSize: size)
            guard !Task.isCancelled, requestedPage == page else { return }
            if requestedPage > 1, value.items.isEmpty {
                page = Int32(clamping: max(1, (value.total + Int64(size) - 1) / Int64(size)))
            }
            records = value
            issue = nil
            loading = false
        } catch {
            guard !Task.isCancelled else { return }
            issue = vaultErrorMessage(error)
            loading = false
        }
    }

    private struct Request: Equatable {
        let expanded: Bool
        let page: Int32
        let revision: Int
    }
}

extension ImportBatchView {
    var sourceTitle: String {
        if mode == .upload { return "本地上传" }
        return "/import" + (sourceSubpath.flatMap { $0.isEmpty ? nil : "/" + $0 } ?? "")
    }
}

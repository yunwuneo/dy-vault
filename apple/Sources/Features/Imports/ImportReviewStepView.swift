import DyVaultCore
import SwiftUI

struct ImportReviewStepView: View {
    let model: ImportWorkbench
    let batch: ImportBatchView
    @State private var grouped = true
    @State private var filter = ReviewFilter.all
    @State private var format: ImportFormat?
    @State private var query = ""
    @State private var editedOnly = false
    @State private var page: Int32 = 1
    @State private var pageSize = 25
    @State private var result: Page<ImportItemView>?
    @State private var issue: String?
    @State private var loading = true
    @State private var editing: ImportItemView?
    @State private var matchedWorkToOpen: RecordID?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            summary
            if batch.targetMode == .creator {
                ImportCreatorReviewConfigView(model: model, batch: batch)
                Picker("候选布局", selection: $grouped) {
                    Text("按博主分组").tag(true)
                    Text("平铺列表").tag(false)
                }.pickerStyle(.segmented)
            }
            if batch.targetMode == .creator && grouped {
                ImportCreatorGroupsView(model: model, batch: batch, row: row)
            } else {
                flatCandidates
            }
        }
        .task(id: batch.targetMode == .creator && grouped ? nil : request) {
            if batch.targetMode != .creator || !grouped { await load(request) }
        }
        .task(id: SummaryScope(batch: batch, refresh: model.needsReviewRefresh)) { await loadSelection() }
        .onChange(of: model.workspace.authorized) { _, authorized in
            guard !authorized else { return }
            matchedWorkToOpen = nil
            editing = nil
        }
        .sheet(item: $editing, onDismiss: openMatchedWork) { item in
            ImportItemOverrideSheet(model: model, item: item) { matchedWorkToOpen = $0 }
        }
    }

    private var flatCandidates: some View {
        VStack(alignment: .leading, spacing: 10) {
            controls
            if let issue {
                VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                    Button("重试") { model.needsReviewRefresh += 1 }
                }
            }
            if let result {
                if result.items.isEmpty && !loading {
                    VaultEmptyState(title: "没有匹配的候选作品", icon: "magnifyingglass") {
                        Button("重置筛选") { filter = .all; format = nil; query = ""; editedOnly = false }
                    }
                }
                LazyVStack(spacing: 7) {
                    ForEach(result.items) { item in row(item) }
                }
                ImportPagination(page: $page, pageSize: pageSize, total: result.total, loading: loading)
            } else if loading {
                ProgressView("正在读取候选作品")
            }
        }
    }

    private func openMatchedWork() {
        guard model.workspace.authorized, let id = matchedWorkToOpen else { return }
        matchedWorkToOpen = nil
        model.workspace.router.showWork(id)
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("预检批次 #\(batch.id)").vaultNumber(.headline)
                Spacer()
                StatusBadge(batch.status.importPresentation)
            }
            Text(batch.sourceTitle).font(.subheadline.monospaced()).privacySensitive()
            if let note = batch.note { Text(note).font(.subheadline).textSelection(.enabled).privacySensitive() }
            Text("扫描 \(batch.scannedEntries.formatted()) 项 · 识别 \(batch.scannedFiles.formatted()) · 忽略 \(batch.ignoredFiles.formatted()) · 候选 \(batch.itemsTotal.formatted())")
                .vaultNumber(.caption).foregroundStyle(.secondary)
            if let date = batch.expiresAt {
                Text("暂存至 \(date.formatted(date: .abbreviated, time: .shortened))").vaultNumber(.caption).foregroundStyle(.secondary)
            }
            if batch.previewTruncated {
                VaultNotice("预检已截断", tone: .warn, icon: "exclamationmark.triangle",
                            message: batch.truncationReason.map { Redactor.redact($0) })
            }
            ImportDiagnostics(code: batch.errorCode, message: batch.errorMessage, warnings: batch.warnings)
            HStack {
                if batch.mode == .directory {
                    Button("重新扫描", systemImage: "arrow.clockwise") { model.askToRescan(batch) }
                        .buttonStyle(.bordered).disabled(model.writesDisabled)
                }
                Button("丢弃批次", systemImage: "trash", role: .destructive) { model.askToCancel(batch) }.buttonStyle(.bordered)
            }.disabled(model.busy)
        }.padding(12).vaultCard()
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 9) {
            ScrollView(.horizontal) {
                HStack(spacing: 7) {
                    ForEach(ReviewFilter.allCases) { option in
                        Button("\(option.title) \(option.count(batch).formatted())") { filter = option; page = 1 }
                            .buttonStyle(.bordered)
                            .tint(filter == option ? VaultColors.accent : .secondary)
                            .accessibilityAddTraits(filter == option ? .isSelected : [])
                    }
                }.padding(.vertical, 3)
            }.scrollIndicators(.hidden)
            TextField("搜索标题、作者、路径或作品 ID", text: $query).textFieldStyle(.roundedBorder)
            ViewThatFits(in: .horizontal) {
                HStack { formatPicker; Toggle("仅看已修正", isOn: $editedOnly); sizePicker }
                    .fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 6) { formatPicker; Toggle("仅看已修正", isOn: $editedOnly); sizePicker }
            }
            bulkBar
        }
        .onChange(of: format) { page = 1 }
        .onChange(of: query) {
            if query.unicodeScalars.count > 256 { query = String(query.unicodeScalars.prefix(256)) }
            page = 1
        }
        .onChange(of: editedOnly) { page = 1 }
        .onChange(of: pageSize) { page = 1 }
    }

    private var formatPicker: some View {
        Picker("识别格式", selection: $format) {
            Text("全部格式").tag(nil as ImportFormat?)
            ForEach(ImportFormat.allCases, id: \.self) { Text($0.importTitle).tag(Optional($0)) }
        }.pickerStyle(.menu)
    }

    private var sizePicker: some View {
        Picker("每页", selection: $pageSize) {
            ForEach([25, 50, 100], id: \.self) { Text("\($0) 条").tag($0) }
        }.pickerStyle(.menu)
    }

    private var bulkBar: some View {
        let eligible = result?.items.filter(\.isSelectable) ?? []
        let selected = eligible.filter(\.selected).count
        return ViewThatFits(in: .horizontal) {
            HStack {
                pageSelect(eligible, selected: selected)
                bulkMenu
            }.fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading, spacing: 5) {
                pageSelect(eligible, selected: selected)
                bulkMenu
            }
        }.disabled(model.writesDisabled || loading)
    }

    private func pageSelect(_ eligible: [ImportItemView], selected: Int) -> some View {
        let all = selected == eligible.count && !eligible.isEmpty
        let symbol = all ? "checkmark.square.fill" : selected > 0 ? "minus.square.fill" : "square"
        return Button(all ? "取消本页全选 (\(selected)/\(eligible.count))" : "本页全选 (\(selected)/\(eligible.count))",
               systemImage: symbol) {
            bulk(all ? .deselectAll : .selectAll, ids: eligible.map(\.id))
        }.buttonStyle(.borderless).disabled(eligible.isEmpty).vaultNumber(.caption)
    }

    private var bulkMenu: some View {
        Menu("批量选择", systemImage: "checklist") {
            Button("全选") { bulk(.selectAll) }
            Button("全不选") { bulk(.deselectAll) }
            Button("仅选新建") { chooseOnly(.selectNew, match: .new) }
            Button("仅选可导入") { chooseOnly(.selectImportable, match: .importable) }
        }
    }

    private func row(_ item: ImportItemView) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Button(item.selected ? "取消选择" : "选择作品", systemImage: item.selected ? "checkmark.square.fill" : "square") {
                model.runWrite {
                    _ = try await model.api.patchImportItem(batch.id, itemID: item.id, .init(selected: !item.selected))
                    model.apply(try await model.api.importBatch(batch.id))
                    model.needsReviewRefresh += 1
                }
            }
            .labelStyle(.iconOnly).buttonStyle(.borderless).vaultHitTarget()
            .disabled(!item.isSelectable || model.writesDisabled)
            .accessibilityAddTraits(item.selected ? .isSelected : [])
            Button { editing = item } label: {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: item.workType.presentation.icon).foregroundStyle(VaultColors.accentText)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.importTitle).font(.subheadline.weight(.semibold)).lineLimit(2)
                        Text(item.reviewSubtitle).vaultNumber(.caption).foregroundStyle(.secondary)
                        if item.creatorAction == .unassigned {
                            Label("未分类", systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(VaultColors.warnText)
                        } else if let name = item.targetCreatorNickname ?? item.targetCreatorName {
                            Text("博主 · \(name)").font(.caption).foregroundStyle(VaultColors.accentText)
                        }
                        if !item.diff.existingAssets.isEmpty || !item.diff.missingAssets.isEmpty || !item.diff.missingFields.isEmpty {
                            Text("已有 \(item.diff.existingAssets.count) 项资产 · 补全 \(item.diff.missingAssets.count) 项资产 / \(item.diff.missingFields.count) 个字段")
                                .vaultNumber(.caption2).foregroundStyle(VaultColors.accentText)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                    VStack(alignment: .trailing, spacing: 4) {
                        StatusBadge(item.matchStatus.importPresentation)
                        Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.secondary).accessibilityHidden(true)
                    }
                }.padding(.vertical, 7).contentShape(.rect)
            }.buttonStyle(.plain).disabled(model.busy)
        }.padding(8).vaultCard(radius: 11)
    }

    private var request: Request {
        .init(filter: filter, format: format, query: query, edited: editedOnly, page: page, pageSize: pageSize,
              revision: model.needsReviewRefresh)
    }

    private func load(_ request: Request) async {
        loading = true
        issue = nil
        do {
            if !request.query.isEmpty { try await Task.sleep(for: .milliseconds(280)) }
            let text = String(request.query.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(256))
            let value = try await model.api.importItems(
                batch.id, matchStatus: request.filter.api, detectedFormat: request.format, editedOnly: request.edited ? true : nil,
                q: text.isEmpty ? nil : text, page: request.page, pageSize: request.pageSize
            )
            guard !Task.isCancelled else { return }
            if request.page > 1, value.items.isEmpty {
                page = Int32(clamping: max(1, (value.total + Int64(request.pageSize) - 1) / Int64(request.pageSize)))
            } else {
                result = value
                loading = false
            }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error); loading = false }
        }
    }

    private func loadSelection() async {
        async let new = try? model.api.importItems(batch.id, matchStatus: .new, selected: true, pageSize: 1).total
        async let merge = try? model.api.importItems(batch.id, matchStatus: .mergeMissing, selected: true, pageSize: 1).total
        async let duplicate = try? model.api.importItems(batch.id, matchStatus: .duplicateSkip, selected: true, pageSize: 1).total
        let counts = await (new, merge, duplicate)
        guard !Task.isCancelled, batch.id == model.batch?.id else { return }
        model.selectedNew = counts.0
        model.selectedMerge = counts.1
        model.selectedDuplicates = counts.2
    }

    private func bulk(_ action: ImportBulkAction, ids: [RecordID]? = nil) {
        model.runWrite {
            var input = ImportBulkSelect(action: action)
            input.itemIDs = ids
            model.apply(try await model.api.bulkSelectImportItems(batch.id, input).batch)
            model.needsReviewRefresh += 1
        }
    }

    private func chooseOnly(_ action: ImportBulkAction, match: ImportMatchFilter) {
        model.runWrite {
            defer { model.needsReviewRefresh += 1 }
            var discard = ImportBulkSelect(action: .deselectAll)
            discard.matchStatus = .duplicateSkip
            model.apply(try await model.api.bulkSelectImportItems(batch.id, discard).batch)
            if match == .new {
                discard.matchStatus = .mergeMissing
                model.apply(try await model.api.bulkSelectImportItems(batch.id, discard).batch)
            }
            model.apply(try await model.api.bulkSelectImportItems(batch.id, .init(action: action)).batch)
        }
    }

    private struct Request: Equatable {
        let filter: ReviewFilter
        let format: ImportFormat?
        let query: String
        let edited: Bool
        let page: Int32
        let pageSize: Int
        let revision: Int
    }

    private struct SummaryScope: Equatable {
        let batch: ImportBatchView
        let refresh: Int
    }
}

struct ImportReviewFooter: View {
    let model: ImportWorkbench
    let batch: ImportBatchView

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 8) {
            ViewThatFits(in: .horizontal) {
                HStack { summary; Spacer(); commit }
                VStack(alignment: .leading, spacing: 8) { summary; commit }
            }
            if batch.targetMode == .creator {
                Toggle("为重复作品补挂博主归属", isOn: $model.attachCreatorOnDuplicate).font(.caption)
            } else if model.selectedDuplicates.map({ $0 > 0 }) ?? (batch.itemsDuplicate > 0 && batch.itemsSelected > 0) {
                Toggle("为重复作品补记本地导入来源", isOn: $model.attachDuplicate).font(.caption)
            }
        }.frame(maxWidth: .infinity, alignment: .leading)
            .padding(12).vaultGlass(in: .rect(cornerRadius: 20, style: .continuous), fallbackFill: VaultColors.glassSurfaceSolid)
            .disabled(model.writesDisabled)
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 3) {
            let parts = ["已选 \(batch.itemsSelected.formatted()) 个", model.selectedNew.map { "新建 \($0.formatted())" },
                         model.selectedMerge.map { "合并 \($0.formatted())" },
                         model.selectedDuplicates.flatMap { $0 > 0 ? "重复 \($0.formatted())" : nil },
                         VaultFormat.bytes(batch.bytesTotal)]
            Text(parts.compactMap { $0 }.joined(separator: " · ")).vaultNumber(.caption.weight(.semibold))
            if batch.targetMode == .creator {
                let count = max(0, batch.creatorGroupsCount - (batch.itemsUnassignedCreator > 0 ? 1 : 0))
                Text("已识别 \(count.formatted()) 位归入博主").font(.caption2).foregroundStyle(.secondary)
                if batch.itemsUnassignedCreator > 0 {
                    Label("\(batch.itemsUnassignedCreator.formatted()) 件未分类，指定博主后可导入", systemImage: "exclamationmark.triangle")
                        .font(.caption2).foregroundStyle(VaultColors.warnText)
                }
            }
            Text("仅补全缺失内容，保留已有归档").font(.caption2).foregroundStyle(.secondary)
        }
    }

    private var commit: some View {
        Button("开始导入 (\(batch.itemsSelected.formatted()))") { model.commit(batch.id) }
            .buttonStyle(.borderedProminent).disabled(batch.itemsSelected == 0)
    }
}

struct ImportPagination: View {
    @Binding var page: Int32
    let pageSize: Int
    let total: Int64
    var loading = false

    var body: some View {
        HStack {
            Button("上一页", systemImage: "chevron.left") { page -= 1 }
                .labelStyle(.vaultIcon).disabled(page <= 1)
            Text("第 \(page.formatted()) 页 · 共 \(total.formatted()) 条").vaultNumber(.caption)
            Button("下一页", systemImage: "chevron.right") { page += 1 }
                .labelStyle(.vaultIcon).disabled(Int64(page) * Int64(pageSize) >= total || page == .max)
            Spacer()
            if loading { ProgressView().controlSize(.small) }
        }.buttonStyle(.borderless).disabled(loading)
    }
}

private enum ReviewFilter: String, CaseIterable, Identifiable {
    case all, importable, new, merge, duplicate, issues
    var id: Self { self }

    var title: String {
        switch self {
        case .all: "全部"
        case .importable: "可导入"
        case .new: "新建"
        case .merge: "合并补全"
        case .duplicate: "重复跳过"
        case .issues: "冲突与异常"
        }
    }

    var api: ImportMatchFilter? {
        switch self {
        case .all: nil
        case .importable: .importable
        case .new: .new
        case .merge: .mergeMissing
        case .duplicate: .duplicateSkip
        case .issues: .issue
        }
    }

    func count(_ batch: ImportBatchView) -> Int64 {
        switch self {
        case .all: batch.itemsTotal
        case .importable: batch.itemsNew + batch.itemsMerge
        case .new: batch.itemsNew
        case .merge: batch.itemsMerge
        case .duplicate: batch.itemsDuplicate
        case .issues: batch.itemsConflict + batch.itemsError
        }
    }
}

extension ImportItemView {
    var isSelectable: Bool { creatorAction != .unassigned && matchStatus != .conflict && matchStatus != .error }
    var importTitle: String {
        let title = displayTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return title.isEmpty || title.range(of: #"\A[0-9]{19}\z"#, options: .regularExpression) != nil ? "无标题作品" : title
    }
    var reviewSubtitle: String {
        let date = publishedAt?.formatted(date: .abbreviated, time: .omitted)
        return [authorNickname.isEmpty ? nil : authorNickname, date, detectedFormat.importTitle, "\(files.count) 个文件",
                VaultFormat.bytes(totalSourceBytes), isLocalID ? "本地编号" : nil, metadataOnly ? "仅元数据" : nil,
                overrides?.isEmpty == false ? "已修正" : nil].compactMap { $0 }.joined(separator: " · ")
    }
}

extension ImportMatch {
    var importPresentation: StatusPresentation {
        switch self {
        case .new: .init("新建", .ok, "plus.circle")
        case .mergeMissing: .init("合并补全", .progress, "arrow.triangle.merge")
        case .duplicateSkip: .init("重复跳过", .neutral, "equal.circle")
        case .conflict: .init("冲突", .danger, "exclamationmark.circle")
        case .error: .init("异常", .danger, "xmark.circle")
        }
    }
}

extension ImportFormat {
    var importTitle: String {
        switch self {
        case .dyVault: "dy-vault 归档"
        case .douyinRaw: "抖音原始 JSON"
        case .ytdlpInfo: "yt-dlp 信息"
        case .flatJson: "平面 JSON"
        case .nfoXml: "NFO / XML"
        case .sidecarTxt: "附属文本"
        case .pureMedia: "纯媒体"
        case .unknown: "未知格式"
        }
    }
}

import DyVaultCore
import SwiftUI

struct ImportCreatorReviewConfigView: View {
    let model: ImportWorkbench
    let batch: ImportBatchView
    @State private var draft = Configuration()
    @State private var original: Configuration?
    @State private var clear = false

    private struct Configuration: Equatable {
        var strategy = ImportCreatorStrategy.autoDir
        var destination = ImportDefaultCreatorDraft()
        var stripRoot: Bool?

        init() {}

        init(_ batch: ImportBatchView) {
            strategy = batch.creatorStrategy ?? .autoDir
            destination = .init(id: batch.defaultCreatorID, name: batch.defaultCreatorName ?? "")
            stripRoot = batch.stripUploadRoot
        }
    }

    var body: some View {
        DisclosureGroup("调整分类方式") {
            VStack(alignment: .leading, spacing: 8) {
                ImportCreatorStrategyPicker(strategy: $draft.strategy)
                if draft.strategy == .singleCreator {
                    ImportDefaultCreatorField(workspace: model.workspace, accountID: batch.targetAccountID, draft: $draft.destination)
                } else if batch.mode == .upload {
                    Picker("上传根目录", selection: $draft.stripRoot) {
                        Text("自动判断").tag(Bool?.none)
                        Text("忽略最外层目录").tag(Optional(true))
                        Text("保留最外层目录").tag(Optional(false))
                    }
                }
                Toggle("清除已手动指定的博主归属", isOn: $clear)
                Button("重新分类", action: apply)
                    .buttonStyle(.borderedProminent).disabled(draft.strategy == .singleCreator && !draft.destination.isValid)
            }.padding(.top, 7)
        }.padding(12).vaultCard()
            .disabled(model.writesDisabled)
            .onChange(of: Configuration(batch), initial: true) { _, configuration in
                if original == nil || (original == draft && !clear) { draft = configuration }
                original = configuration
            }
    }

    private func apply() {
        let single = draft.strategy == .singleCreator
        let input = ImportCreatorConfigPatch(
            creatorStrategy: draft.strategy,
            defaultCreatorID: (single ? draft.destination.id : nil).map { .value($0) } ?? .null,
            defaultCreatorName: (single ? draft.destination.validName : nil).map { .value($0) } ?? .null,
            stripUploadRoot: batch.mode == .upload ? ((single ? nil : draft.stripRoot).map { .value($0) } ?? .null) : .omitted,
            clearItemOverrides: clear
        )
        model.runWrite {
            model.apply(try await model.api.patchImportCreatorConfig(batch.id, input))
            if let current = model.batch, current.id == batch.id {
                let configuration = Configuration(current)
                draft = configuration
                original = configuration
            }
            model.needsReviewRefresh += 1
            clear = false
        }
    }
}

struct ImportCreatorGroupsView<ItemRow: View>: View {
    let model: ImportWorkbench
    let batch: ImportBatchView
    @ViewBuilder let row: (ImportItemView) -> ItemRow
    @State private var page: Int32 = 1
    @State private var groups: Page<ImportCreatorGroupView>?
    @State private var issue: String?
    @State private var loading = true
    @State private var revision = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let issue {
                VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                    Button("重试") { revision += 1 }
                }
            }
            if let groups {
                if groups.items.isEmpty && !loading { Text("未识别到博主分组。").foregroundStyle(.secondary) }
                LazyVStack(spacing: 9) {
                    ForEach(groups.items) { group in
                        ImportCreatorGroupCard(model: model, batch: batch, group: group, row: row)
                    }
                }
                ImportPagination(page: $page, pageSize: 25, total: groups.total, loading: loading)
            } else if loading {
                ProgressView("正在读取博主分组…")
            }
        }
        .task(id: [Int(page), model.needsReviewRefresh, revision]) { await load() }
    }

    private func load() async {
        loading = true
        issue = nil
        do {
            let value = try await model.api.importCreatorGroups(batch.id, page: page)
            guard !Task.isCancelled else { return }
            if value.items.isEmpty && page > 1 {
                page = Int32(clamping: max(1, (value.total + 24) / 25))
            } else { groups = value; loading = false }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error); loading = false }
        }
    }
}

private struct ImportCreatorGroupCard<ItemRow: View>: View {
    let model: ImportWorkbench
    let batch: ImportBatchView
    let group: ImportCreatorGroupView
    @ViewBuilder let row: (ImportItemView) -> ItemRow

    @State private var expanded = false
    @State private var page: Int32 = 1
    @State private var items: Page<ImportItemView>?
    @State private var loading = false
    @State private var issue: String?
    @State private var revision = 0
    @State private var mapping = false

    private var unassigned: Bool { group.creatorAction == .unassigned }
    private var selectable: Int64 { max(0, group.itemsTotal - group.itemsConflict - group.itemsError) }
    private var selectedAll: Bool { selectable > 0 && group.itemsSelected >= selectable }
    private var name: String { unassigned ? "未分类" : group.targetCreatorNickname ?? group.targetCreatorName ?? "未命名博主" }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            VaultFlowLayout {
                Button(selectedAll ? "取消整组选择" : "选择整组",
                       systemImage: selectedAll ? "checkmark.square.fill" : group.itemsSelected > 0 ? "minus.square.fill" : "square",
                       action: toggleGroup)
                    .labelStyle(.iconOnly).buttonStyle(.borderless)
                    .accessibilityValue("\(group.itemsSelected)/\(selectable)")
                    .disabled(unassigned || selectable == 0 || model.writesDisabled)
                Button(name, systemImage: expanded ? "chevron.down" : "chevron.right") { expanded.toggle() }
                    .buttonStyle(.plain).font(.headline)
                    .accessibilityValue(expanded ? "已展开" : "已折叠")
                StatusBadge(unassigned ? .init("待指定博主", .warn, "exclamationmark.triangle")
                    : group.creatorAction == .matchExisting ? .init("已匹配已有博主", .ok, "checkmark.circle")
                    : .init("将新建本地博主", .progress, "person.crop.circle.badge.plus"))
                if batch.targetAccountID != nil {
                    Button(unassigned ? "指定博主" : "修改映射", systemImage: "arrow.triangle.merge") { mapping = true }
                        .buttonStyle(.bordered).disabled(model.writesDisabled)
                }
            }
            Text("\(group.itemsTotal.formatted()) 件作品 · 已选 \(group.itemsSelected.formatted())")
                .vaultNumber(.caption).foregroundStyle(.secondary)
            if group.itemsAttachableDuplicate > 0 {
                Text("\(group.itemsAttachableDuplicate.formatted()) 件重复作品可补挂博主归属").font(.caption)
            }
            if group.detectedSecUIDs.count > 1 {
                Label("识别到多个不同的 sec_uid，请核对博主归属。", systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(VaultColors.warnText)
            }
            if expanded { candidates }
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(11).vaultCard(radius: VaultRadius.md)
        .overlay {
            if unassigned {
                RoundedRectangle(cornerRadius: VaultRadius.md, style: .continuous).strokeBorder(VaultColors.warnBorder, lineWidth: 1.5)
                    .allowsHitTesting(false)
            }
        }
        .onAppear { if items == nil && unassigned { expanded = true } }
        .task(id: expanded ? [Int(page), model.needsReviewRefresh, revision] : nil) {
            if expanded { await load() }
        }
        .sheet(isPresented: $mapping) {
            if let accountID = batch.targetAccountID {
                CreatorMapSheet(workspace: model.workspace, accountID: accountID, title: "映射博主分组",
                                suggestedName: group.targetCreatorName, groupSize: group.itemsTotal,
                                alreadyUnassigned: unassigned) { action, auto in
                    try await model.remap(batch.id, .init(selector: .group(group.id), action: action, autoSelect: auto))
                }
            }
        }
    }

    private var candidates: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let issue {
                VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                    Button("重试") { revision += 1 }
                }
            }
            if let items {
                ForEach(items.items) { item in row(item) }
                ImportPagination(page: $page, pageSize: 25, total: items.total, loading: loading)
            } else if loading { ProgressView("正在读取组内候选作品…") }
        }
    }

    private func load() async {
        loading = true
        issue = nil
        do {
            let result = try await model.api.importItems(batch.id, creatorGroupKey: group.id, page: page)
            guard !Task.isCancelled else { return }
            if result.items.isEmpty && page > 1 {
                page = Int32(clamping: max(1, (result.total + 24) / 25))
            } else { items = result; loading = false }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error); loading = false }
        }
    }

    private func toggleGroup() {
        guard !unassigned else { return }
        var input = ImportBulkSelect(action: selectedAll ? .deselectAll : .selectAll)
        input.creatorGroupKey = group.id
        model.runWrite {
            model.apply(try await model.api.bulkSelectImportItems(batch.id, input).batch)
            model.needsReviewRefresh += 1
        }
    }
}

import DyVaultCore
import SwiftUI

struct ImportItemOverrideSheet: View {
    let model: ImportWorkbench
    let item: ImportItemView
    let openMatchedWork: (RecordID) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var draft: OverrideDraft
    @State private var pending = false
    @State private var mapping = false
    @State private var creatorOverride: ImportCreatorOverride?
    @State private var discard = false
    @State private var reset = false
    @State private var issue: String?

    init(model: ImportWorkbench, item: ImportItemView, openMatchedWork: @escaping (RecordID) -> Void) {
        self.model = model
        self.item = item
        self.openMatchedWork = openMatchedWork
        _draft = State(initialValue: OverrideDraft(item))
    }

    private var original: OverrideDraft { .init(item) }
    private var dirty: Bool { draft != original || creatorOverride != nil }

    var body: some View {
        NavigationStack {
            Form {
                Section("修正元数据") {
                    TextField("作品 ID", text: $draft.id, prompt: Text(item.effectiveAwemeID ?? "保留识别值"))
                        .monospaced().autocorrectionDisabled()
                        #if os(iOS)
                        .keyboardType(.asciiCapableNumberPad)
                        #endif
                    Text(item.isLocalID ? "当前是本地编号。留空恢复识别值。" : "填写 1–32 位数字。留空恢复识别值。")
                        .font(.caption).foregroundStyle(.secondary)
                    TextField("标题 / 描述", text: $draft.title, prompt: Text(item.importTitle), axis: .vertical)
                        .lineLimit(2...6)
                    TextField("作者昵称", text: $draft.author, prompt: Text(item.authorNickname))
                    Toggle("修正发布时间", isOn: $draft.hasDate)
                    if draft.hasDate {
                        DatePicker("发布时间", selection: $draft.date, displayedComponents: [.date, .hourAndMinute])
                        Stepper("秒 \(Calendar.current.component(.second, from: draft.date).formatted())",
                                value: Binding(get: { Calendar.current.component(.second, from: draft.date) },
                                               set: setSeconds), in: 0...59)
                    } else if let date = item.publishedAt {
                        Text("识别值 \(date.formatted(date: .abbreviated, time: .standard))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    TextField("话题标签（逗号或空格分隔）", text: $draft.tags, axis: .vertical)
                        .lineLimit(1...3)
                    if let detail = draft.validationIssue { Text(detail).font(.caption).foregroundStyle(VaultColors.warnText) }
                    if let issue { VaultNotice(issue, tone: .danger, icon: "exclamationmark.circle") }
                    Button("恢复识别值", role: .destructive) { reset = true }
                        .disabled(model.writesDisabled || item.overrides?.isEmpty != false && !dirty)
                }
                if model.batch?.targetMode == .creator {
                    Section("博主归属") {
                        Text(creatorMappingLabel)
                        Button("调整博主归属", systemImage: "arrow.triangle.merge") { mapping = true }
                            .disabled(model.writesDisabled || model.batch?.targetAccountID == nil)
                    }
                }
                comparison
                Section("配对文件") {
                    if item.files.isEmpty {
                        Text("此候选条目只包含元数据。").foregroundStyle(.secondary)
                    } else if item.files.count > 4 {
                        DisclosureGroup("展开 \(item.files.count) 个文件") { pairedFiles }
                    } else { pairedFiles }
                }
                Section {
                    DisclosureGroup("识别信息") {
                        if let source = item.idSource { LabeledContent("ID 来源", value: source) }
                        LabeledContent("识别置信度", value: item.confidence.formatted(.percent.precision(.fractionLength(0...2))))
                        if let sha = item.primarySha256 {
                            LabeledContent("主媒体 SHA-256") { Text(sha).monospaced().textSelection(.enabled) }
                        }
                        if let reason = item.matchReason { LabeledContent("匹配原因", value: Redactor.redact(reason)) }
                    }
                    ImportDiagnostics(code: item.errorCode, message: item.errorMessage, warnings: item.warnings)
                }
            }
            .formStyle(.grouped)
            .disabled(pending)
            .navigationTitle("修正元数据")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { if dirty { discard = true } else { dismiss() } }.disabled(pending)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(pending ? "正在保存…" : "保存修正") {
                        save(.init(overrides: draft == original ? nil : draft.patch(comparedTo: original), creatorOverride: creatorOverride))
                    }
                    .disabled(pending || model.writesDisabled || !dirty || draft.validationIssue != nil)
                }
            }
        }
        .sheet(isPresented: $mapping) {
            if let accountID = model.batch?.targetAccountID {
                CreatorMapSheet(workspace: model.workspace, accountID: accountID, title: "调整博主归属",
                                suggestedName: item.targetCreatorName) { action, _ in
                    creatorOverride = action
                }
            }
        }
        .interactiveDismissDisabled(dirty || pending)
        .confirmationDialog("放弃未保存的修正？", isPresented: $discard, titleVisibility: .visible) {
            Button("放弃修正", role: .destructive) { dismiss() }
            Button("继续编辑", role: .cancel) {}
        }
        .confirmationDialog("恢复所有识别值？", isPresented: $reset, titleVisibility: .visible) {
            Button("恢复识别值", role: .destructive) {
                if item.overrides?.isEmpty == false { save(.init(resetOverrides: true)) }
                else { draft = original; creatorOverride = nil }
            }
            Button("取消", role: .cancel) {}
        }
        #if os(macOS)
        .frame(width: 520).frame(minHeight: 520)
        #endif
    }

    private var creatorMappingLabel: String {
        switch creatorOverride {
        case .creator(let id): "将归入博主 #\(id)"
        case .createName(let name): "将归入本地博主 · \(name)"
        case .unassigned: "将移到未分类"
        case .reset: "将恢复自动识别"
        case nil: item.targetCreatorNickname ?? item.targetCreatorName ?? "未分类"
        }
    }

    @ViewBuilder private var comparison: some View {
        if let id = item.matchedWorkID ?? item.diff.existingWorkID {
            Section("匹配对比") {
                Button("打开已有作品", systemImage: "arrow.up.right.square") {
                    openMatchedWork(id)
                    dismiss()
                }.disabled(dirty)
                importAssets("已有保留", assets: item.diff.existingAssets)
                importAssets("本次补全", assets: item.diff.missingAssets)
                if !item.diff.missingFields.isEmpty {
                    LabeledContent("本次补全字段", value: item.diff.missingFields.joined(separator: "、"))
                }
                let raw = [item.diff.willWriteRawInitial ? "首次原始快照" : nil,
                           item.diff.willWriteRawLatest ? "最新原始快照" : nil,
                           item.diff.willWriteImportSource ? "导入原始元数据" : nil].compactMap { $0 }
                if !raw.isEmpty { LabeledContent("本次写入快照", value: raw.joined(separator: "、")) }
            }
        }
    }

    private func importAssets(_ title: String, assets: [ImportAssetKey]) -> some View {
        let values = assets.map { "\($0.role.title) #\($0.sortOrder)" }
        return LabeledContent(title, value: values.isEmpty ? "无资产" : values.joined(separator: "、"))
    }

    private var pairedFiles: some View {
        ForEach(Array(item.files.enumerated()), id: \.offset) { _, file in
            VStack(alignment: .leading, spacing: 4) {
                Text(file.relPath).font(.caption.monospaced()).textSelection(.enabled).privacySensitive()
                Text([file.role?.title, VaultFormat.bytes(file.fileSizeBytes)].compactMap { $0 }.joined(separator: " · "))
                    .vaultNumber(.caption2).foregroundStyle(.secondary)
            }
        }
    }

    private func setSeconds(_ second: Int) {
        let offset = second - Calendar.current.component(.second, from: draft.date)
        draft.date.addTimeInterval(TimeInterval(offset))
    }

    private func save(_ patch: ImportItemPatch) {
        guard !pending, !model.writesDisabled else { return }
        pending = true
        issue = nil
        Task {
            defer { pending = false }
            do {
                _ = try await model.api.patchImportItem(item.batchID, itemID: item.id, patch)
                await model.refreshBatch(item.batchID)
                model.needsReviewRefresh += 1
                dismiss()
            } catch {
                issue = vaultErrorMessage(error)
            }
        }
    }
}

private struct OverrideDraft: Equatable {
    var id: String
    var title: String
    var author: String
    var hasDate: Bool
    var date: Date
    var tags: String

    init(_ item: ImportItemView) {
        let overrides = item.overrides ?? [:]
        func value(_ key: String) -> String {
            if case .string(let text) = overrides[key] { return text }
            return ""
        }
        id = value("aweme_id")
        title = value("desc_text")
        author = value("author_nickname")
        hasDate = !value("published_at").isEmpty
        date = item.publishedAt ?? item.createdAt
        if case .array(let list) = overrides["hashtags"] {
            tags = list.compactMap {
                if case .string(let tag) = $0 { return tag }
                return nil
            }.joined(separator: "，")
        } else { tags = "" }
    }

    private var tagList: [String] {
        tags.split(whereSeparator: { $0 == "," || $0 == "，" || $0.isWhitespace }).map(String.init)
    }

    var validationIssue: String? {
        if !id.isEmpty, id.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) == nil { return "作品 ID 必须为 1–32 位数字。" }
        if title.unicodeScalars.count > 4_096 { return "标题或描述最多 4,096 个字符。" }
        if author.unicodeScalars.count > 256 { return "作者昵称最多 256 个字符。" }
        if tagList.count > 128 || tagList.contains(where: { $0.unicodeScalars.count > 128 }) {
            return "最多填写 128 个话题，每个不超过 128 个字符。"
        }
        return nil
    }

    func patch(comparedTo original: Self) -> ImportItemOverrides {
        func field(_ value: String, original: String) -> PatchField<String> {
            if value == original { return .omitted }
            return value.isEmpty ? .null : .value(value)
        }
        var patch = ImportItemOverrides()
        patch.awemeID = field(id, original: original.id)
        patch.descText = field(title, original: original.title)
        patch.authorNickname = field(author, original: original.author)
        if hasDate != original.hasDate || hasDate && date != original.date {
            patch.publishedAt = hasDate ? .value(date.ISO8601Format()) : .null
        }
        if tagList != original.tagList { patch.hashtags = .value(tagList) }
        return patch
    }
}

struct ImportDiagnostics: View {
    let code: String?
    let message: String?
    let warnings: [String]

    var body: some View {
        if code != nil || message != nil || !warnings.isEmpty {
            DisclosureGroup("错误与告警") {
                VStack(alignment: .leading, spacing: 5) {
                    if let code {
                        Text(ErrorMessageCatalog.message(for: code, fallback: Redactor.redact(message ?? code)))
                            .foregroundStyle(VaultColors.dangerText)
                        HStack {
                            Text(Redactor.redact(code)).monospaced().textSelection(.enabled)
                            Button("复制错误码", systemImage: "document.on.document") { copyWorkText(Redactor.redact(code)) }
                                .labelStyle(.vaultIcon).buttonStyle(.borderless)
                        }
                    }
                    if let message { Text(Redactor.redact(message)).textSelection(.enabled) }
                    ForEach(warnings.indices, id: \.self) { index in
                        Label(Redactor.redact(warnings[index]), systemImage: "exclamationmark.triangle")
                            .foregroundStyle(VaultColors.warnText)
                    }
                }.padding(.top, 5)
            }.font(.caption)
        }
    }
}

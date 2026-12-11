import DyVaultCore
import SwiftUI
import UniformTypeIdentifiers

struct RawJsonViewer: View {
    let workspace: VaultWorkspace
    private var session: VaultSession { workspace.session }
    let work: WorkSummary
    @Binding var variant: RawVariant
    var onNavigate: () -> Void = {}
    @State private var storageFailure = false
    @State private var payloads: [RawVariant: RawJsonPayload] = [:]
    @State private var issue: String?
    @State private var revision = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Picker("原始 JSON 变体", selection: $variant) {
                ForEach([RawVariant.latest, .initial, .tombstone, .importSource], id: \.self) { item in
                    Text(item.title + (available(item) ? "" : " · 无文件")).tag(item).disabled(!available(item))
                }
            }
            if let payload = payloads[variant] {
                RawJsonContent(payload: payload, exportName: "\(work.awemeID)_raw_\(variant.rawValue).json")
                    .id(variant)
            } else if !available(variant) {
                Label("当前作品没有\(variant.title) JSON", systemImage: "doc.text").foregroundStyle(.secondary)
            } else if workspace.storageOffline || storageFailure {
                VaultNotice(status: .init("媒体库离线，暂时无法读取原始 JSON", .warn, "externaldrive.badge.xmark")) {
                    Button("排查存储") {
                        onNavigate()
                        workspace.router.openSettings(.storage(.overview))
                    }
                    Button("重新加载") { revision += 1 }
                }
            } else if let issue {
                VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) { Button("重新加载") { revision += 1 } }
            } else {
                ProgressView("正在读取原始 JSON…")
            }
        }
        .task(id: Load(variant: variant, revision: revision, epoch: session.authEpoch, offline: workspace.storageOffline)) {
            let requested = variant
            issue = nil
            storageFailure = false
            guard payloads[requested] == nil, available(requested), !workspace.storageOffline else { return }
            do {
                let data = try await session.api.rawWork(work.id, variant: requested)
                let result = await Task.detached(priority: .utility) { RawJsonPayload(data) }.value
                try Task.checkCancellation()
                payloads[requested] = result
            } catch {
                if !Task.isCancelled {
                    storageFailure = (error as? DyVaultError)?.isStorageOffline == true
                    if !storageFailure { issue = vaultErrorMessage(error) }
                }
            }
        }
        .onChange(of: session.authEpoch) { payloads = [:] }
    }

    private struct Load: Equatable { let variant: RawVariant; let revision: Int; let epoch: UInt64; let offline: Bool }

    private func available(_ item: RawVariant) -> Bool {
        switch item {
        case .latest: work.hasRawLatest
        case .initial: work.hasRawInitial
        case .tombstone: work.hasRawTombstone
        case .importSource: work.hasImportSource
        }
    }
}

extension RawVariant {
    var title: String {
        switch self {
        case .latest: "最新"
        case .initial: "首次"
        case .tombstone: "失效存根"
        case .importSource: "导入原文"
        }
    }
}

private struct RawJsonPayload: Sendable {
    static let treeLimit = 512 * 1024
    static let previewLimit = 2 * 1024 * 1024
    let data: Data
    let root: RawJsonNode?
    let lines: [String]

    init(_ data: Data) {
        self.data = data
        let raw = String(decoding: data.prefix(Self.previewLimit), as: UTF8.self)
        lines = raw.split(separator: "\n", omittingEmptySubsequences: false).flatMap { line -> [String] in
            guard !line.isEmpty else { return [""] }
            var rows: [String] = []
            var start = line.startIndex
            while start < line.endIndex {
                let end = line.index(start, offsetBy: 768, limitedBy: line.endIndex) ?? line.endIndex
                rows.append(String(line[start..<end]))
                start = end
            }
            return rows
        }
        if data.count <= Self.treeLimit, let value = try? JSONDecoder().decode(JSONValue.self, from: data) {
            root = RawJsonNode(value, id: "root", label: "", depth: 0, encoder: JSONEncoder())
        } else {
            root = nil
        }
    }
}

private struct RawJsonNode: Identifiable, Sendable {
    enum Style: Sendable { case group, string, value }
    let id: String
    let label: String
    let depth: Int
    let text: String
    let style: Style
    let children: [Self]

    init(_ value: JSONValue, id: String, label: String, depth: Int, encoder: JSONEncoder) {
        self.id = id
        self.label = label
        self.depth = depth
        switch value {
        case .object(let values) where depth < 100:
            text = "{\(values.count)}"
            style = .group
            children = values.keys.sorted().enumerated().compactMap { index, key in
                values[key].map { Self($0, id: "\(id)/\(index)", label: key, depth: depth + 1, encoder: encoder) }
            }
        case .array(let values) where depth < 100:
            text = "[\(values.count)]"
            style = .group
            if values.count > 20 {
                children = stride(from: 0, to: values.count, by: 20).map { first in
                    let end = min(first + 20, values.count)
                    let groupID = "\(id)/group\(first)"
                    let rows = (first..<end).map {
                        Self(values[$0], id: "\(groupID)/\($0)", label: "[\($0)]", depth: depth + 2, encoder: encoder)
                    }
                    return Self(id: groupID, label: "[\(first)…\(end - 1)]", depth: depth + 1, children: rows)
                }
            } else {
                children = values.enumerated().map {
                    Self($0.element, id: "\(id)/\($0.offset)", label: "[\($0.offset)]", depth: depth + 1, encoder: encoder)
                }
            }
        default:
            text = (try? encoder.encode(value)).map { String(decoding: $0, as: UTF8.self) } ?? "—"
            if case .string = value { style = .string } else { style = .value }
            children = []
        }
    }

    private init(id: String, label: String, depth: Int, children: [Self]) {
        self.id = id
        self.label = label
        self.depth = depth
        self.children = children
        style = .group
        text = ""
    }

    func visibleRows(open: (Self) -> Bool, into rows: inout [Self]) {
        rows.append(self)
        if open(self) {
            for child in children { child.visibleRows(open: open, into: &rows) }
        }
    }

    func search(_ term: String, into result: inout RawJsonMatches) -> Bool {
        let matched = label.localizedCaseInsensitiveContains(term) || text.localizedCaseInsensitiveContains(term)
        if matched { result.ids.append(id) }
        var hasChildMatch = false
        for child in children {
            if child.search(term, into: &result) { hasChildMatch = true }
        }
        if hasChildMatch { result.ancestors.insert(id) }
        return matched || hasChildMatch
    }
}

private struct RawJsonMatches: Sendable {
    var ids: [String] = []
    var ancestors: Set<String> = []
    var lines: [Int] = []
}

private struct RawJsonContent: View {
    let payload: RawJsonPayload
    let exportName: String
    @State private var rawMode = false
    @State private var query = ""
    @State private var allOpen = false
    @State private var overrides: [String: Bool] = [:]
    @State private var matches = RawJsonMatches()
    @State private var hit = 0
    @State private var exporting = false
    @State private var copied = false
    @State private var issue: String?

    private var treeMode: Bool { !rawMode && payload.root != nil }
    private var totalHits: Int { treeMode ? matches.ids.count : matches.lines.count }
    private var cleanedQuery: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if payload.data.count > RawJsonPayload.treeLimit {
                Text("文件超过 512 KiB，使用原文预览。").font(.caption).foregroundStyle(.secondary)
            }
            if payload.data.count > RawJsonPayload.previewLimit {
                Text("预览显示前 2 MiB，可复制或导出完整内容。").font(.caption).foregroundStyle(.secondary)
            }
            TextField("搜索 JSON 关键词", text: $query)
                .textFieldStyle(.roundedBorder).autocorrectionDisabled()
            controls
            ScrollViewReader { reader in
                ScrollView([.vertical, .horizontal]) {
                    if treeMode { treeRows } else { rawLines }
                }
                .frame(height: 310)
                .background(VaultColors.surfaceSubtle, in: .rect(cornerRadius: 8))
                .onChange(of: hit) { scrollToHit(reader) }
                .onChange(of: totalHits) { scrollToHit(reader) }
            }
            if let issue { VaultNotice(issue) }
        }
        .task(id: SearchRequest(query: cleanedQuery, treeMode: treeMode)) {
            let term = cleanedQuery
            let tree = treeMode
            let source = payload
            let result = await Task.detached(priority: .userInitiated) {
                var result = RawJsonMatches()
                guard !term.isEmpty else { return result }
                if tree, let root = source.root {
                    _ = root.search(term, into: &result)
                } else {
                    for (index, line) in source.lines.enumerated()
                        where line.localizedCaseInsensitiveContains(term) {
                        result.lines.append(index)
                    }
                }
                return result
            }.value
            guard !Task.isCancelled else { return }
            matches = result
            hit = 0
        }
        .fileExporter(isPresented: $exporting, document: RawJsonDocument(data: payload.data), contentType: .json,
                      defaultFilename: exportName) { result in
            if case .failure(let error) = result { issue = vaultErrorMessage(error) }
        }
    }

    private struct SearchRequest: Equatable { let query: String; let treeMode: Bool }

    private var controls: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { modeControls; Spacer(minLength: 0); actions }
            VStack(alignment: .leading, spacing: 8) { modeControls; actions }
        }.font(.caption).buttonStyle(.borderless)
    }

    private var modeControls: some View {
        HStack(spacing: 8) {
            if payload.root != nil {
                Picker("显示模式", selection: $rawMode) {
                    Text("树形").tag(false)
                    Text("原文").tag(true)
                }.pickerStyle(.segmented).labelsHidden().fixedSize()
            }
            if treeMode {
                Button(allOpen ? "收起至 2 层" : "展开全部") {
                    allOpen.toggle()
                    overrides = [:]
                }
            }
        }
    }

    private var actions: some View {
        HStack(spacing: 7) {
            if !cleanedQuery.isEmpty {
                Button("上一个匹配", systemImage: "chevron.up") {
                    if totalHits > 0 { hit = (hit + totalHits - 1) % totalHits }
                }.labelStyle(.vaultIcon).disabled(totalHits == 0)
                Text("\(totalHits == 0 ? 0 : hit + 1) / \(totalHits)").monospacedDigit()
                Button("下一个匹配", systemImage: "chevron.down") {
                    if totalHits > 0 { hit = (hit + 1) % totalHits }
                }.labelStyle(.vaultIcon).disabled(totalHits == 0)
            }
            Button(copied ? "已复制 JSON" : "复制 JSON", systemImage: copied ? "checkmark" : "document.on.document") {
                copyWorkText(String(decoding: payload.data, as: UTF8.self))
                copied = true
            }.labelStyle(.vaultIcon)
            Button("导出 JSON", systemImage: "square.and.arrow.up") { exporting = true }.labelStyle(.vaultIcon)
        }
    }

    private var treeRows: some View {
        var rows: [RawJsonNode] = []
        payload.root?.visibleRows(open: isOpen, into: &rows)
        let selected = matches.ids.indices.contains(hit) ? matches.ids[hit] : nil
        return LazyVStack(alignment: .leading, spacing: 3) {
            ForEach(rows) { row in
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    if row.children.isEmpty {
                        Color.clear.frame(width: 15, height: 1)
                    } else {
                        Button {
                            overrides[row.id] = !isOpen(row)
                        } label: {
                            Image(systemName: isOpen(row) ? "chevron.down" : "chevron.right").frame(width: 15)
                        }
                        .accessibilityLabel((isOpen(row) ? "折叠 " : "展开 ") + (row.label.isEmpty ? "根节点" : row.label))
                        .buttonStyle(.plain)
                    }
                    if !row.label.isEmpty {
                        Text(highlight(row.label, color: VaultColors.accentText))
                        Text(":").foregroundStyle(.secondary)
                    }
                    Text(highlight(row.text, color: row.style == .string ? VaultColors.okText
                                   : row.style == .group ? VaultColors.textSecondary : VaultColors.codecText))
                        .lineLimit(6)
                }
                .padding(.leading, CGFloat(min(row.depth, 18)) * 12)
                .background(row.id == selected ? VaultColors.warnBg : .clear, in: .rect(cornerRadius: 4))
                .id(row.id)
            }
        }.font(.caption.monospaced()).textSelection(.enabled).padding(9)
    }

    private var rawLines: some View {
        let lines = payload.lines
        let selected = matches.lines.indices.contains(hit) ? matches.lines[hit] : nil
        return LazyVStack(alignment: .leading, spacing: 2) {
            ForEach(lines.indices, id: \.self) { index in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text((index + 1).formatted(.number.grouping(.never))).foregroundStyle(.secondary).frame(width: 46, alignment: .trailing)
                    Text(highlight(lines[index], color: VaultColors.textPrimary))
                }
                .background(index == selected ? VaultColors.warnBg : .clear, in: .rect(cornerRadius: 4))
                .id(index)
            }
        }.font(.caption.monospaced()).textSelection(.enabled).padding(9)
    }

    private func isOpen(_ row: RawJsonNode) -> Bool {
        if matches.ancestors.contains(row.id) { return true }
        return overrides[row.id] ?? (allOpen || (row.depth < 2 && !row.id.contains("/group")))
    }

    private func highlight(_ value: String, color: Color) -> AttributedString {
        var text = AttributedString(value)
        text.foregroundColor = color
        guard !cleanedQuery.isEmpty else { return text }
        var range = text.startIndex..<text.endIndex
        for _ in 0..<64 {
            guard let found = text[range].range(of: cleanedQuery, options: [.caseInsensitive, .diacriticInsensitive]),
                  !found.isEmpty else { break }
            text[found].backgroundColor = VaultColors.warnBg
            range = found.upperBound..<text.endIndex
        }
        return text
    }

    private func scrollToHit(_ reader: ScrollViewProxy) {
        if treeMode, matches.ids.indices.contains(hit) { reader.scrollTo(matches.ids[hit], anchor: .center) }
        if !treeMode, matches.lines.indices.contains(hit) { reader.scrollTo(matches.lines[hit], anchor: .center) }
    }
}

private struct RawJsonDocument: FileDocument {
    static let readableContentTypes: [UTType] = [.json]
    let data: Data

    init(data: Data) { self.data = data }
    init(configuration: ReadConfiguration) throws { data = configuration.file.regularFileContents ?? Data() }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper(regularFileWithContents: data) }
}

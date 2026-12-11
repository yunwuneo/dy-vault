import DyVaultCore
import SwiftUI

struct AuthorPickerSheet: View {
    @Environment(\.dismiss) private var dismiss
    let session: VaultSession
    let accountID: RecordID?
    let includeRemoved: Bool
    let selectedID: String?
    let choose: (AuthorAggregate?) -> Void
    @State private var query = ""
    @State private var request = 0
    @State private var page: Int32 = 1
    @State private var items: [AuthorAggregate] = []
    @State private var total: Int64 = 0
    @State private var busy = false
    @State private var issue: String?

    var body: some View {
        #if os(macOS)
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Button { dismiss() } label: {
                    Label("返回", systemImage: "chevron.left").labelStyle(.iconOnly).vaultHitTarget()
                }.buttonStyle(.plain).accessibilityLabel("返回")
                Text("选择作者").font(.headline)
                Spacer(minLength: 8)
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass").font(.caption).foregroundStyle(.secondary)
                    TextField("搜索作者昵称或抖音号", text: $query)
                        .textFieldStyle(.plain)
                        .font(.subheadline)
                    if !query.isEmpty {
                        Button { query = "" } label: {
                            Image(systemName: "xmark.circle.fill").font(.caption).foregroundStyle(.secondary)
                        }.buttonStyle(.plain).accessibilityLabel("清除搜索")
                    }
                }
                .padding(.horizontal, 8).padding(.vertical, 5)
                .background(.quaternary.opacity(0.6), in: .capsule)
                .frame(minWidth: 160, maxWidth: 220)
            }
            .padding(.horizontal, 12).padding(.vertical, 10)
            Divider()
            authorList
        }
        #else
        authorList
            .navigationTitle("选择作者")
            .searchable(text: $query, prompt: "搜索作者昵称或抖音号")
        #endif
    }

    private var authorList: some View {
        List {
            Button {
                pick(nil)
            } label: {
                HStack {
                    Text("全部作者")
                    Spacer()
                    if selectedID == nil { Image(systemName: "checkmark").foregroundStyle(VaultColors.accentText) }
                }
            }
            ForEach(items.indices, id: \.self) { index in
                let item = items[index]
                Button {
                    pick(item)
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(item.nickname.isEmpty ? "未知作者" : item.nickname)
                            if let unique = item.uniqueID, !unique.isEmpty { Text("@\(unique)").font(.caption).foregroundStyle(.secondary) }
                            if item.secUID?.isEmpty != false {
                                Text("该作者暂无可用于筛选的 sec_uid").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        Spacer()
                        Text("\(item.archivedWorks.formatted()) 已归档").vaultNumber(.caption)
                        if let id = item.secUID, selectedID == id {
                            Image(systemName: "checkmark").foregroundStyle(VaultColors.accentText)
                        }
                    }
                }.disabled(item.secUID?.isEmpty != false)
            }
            if busy { ProgressView("正在查找作者…") }
            else if let issue {
                VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) { Button("重试") { request += 1 } }
            } else if Int64(items.count) < total, page < Int32.max {
                Button("加载更多作者") { page += 1 }
            } else if items.isEmpty { Text("没有匹配的作者").foregroundStyle(.secondary) }
        }
        .task(id: query) {
            page = 1
            items = []
            total = 0
            request += 1
        }
        .task(id: Request(query: query, page: page, revision: request)) {
            let currentQuery = query
            let currentPage = page
            issue = nil
            busy = true
            do {
                if currentPage == 1 { try await Task.sleep(for: .milliseconds(220)) }
                let value = currentQuery.trimmingCharacters(in: .whitespacesAndNewlines)
                let result = try await session.api.authors(q: value.isEmpty ? nil : value, accountID: accountID,
                                                          includeRemovedRelations: includeRemoved, page: currentPage)
                try Task.checkCancellation()
                guard currentQuery == query, currentPage == page else { return }
                if currentPage == 1 { items = result.items } else { items.append(contentsOf: result.items) }
                total = result.total
            } catch {
                if !Task.isCancelled { issue = vaultErrorMessage(error) }
            }
            if !Task.isCancelled { busy = false }
        }
    }

    private struct Request: Equatable { let query: String; let page: Int32; let revision: Int }

    private func pick(_ item: AuthorAggregate?) {
        choose(item)
        dismiss()
    }
}

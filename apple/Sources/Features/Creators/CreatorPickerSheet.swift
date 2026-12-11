import DyVaultCore
import SwiftUI

struct CreatorPickerSheet: View {
    let workspace: VaultWorkspace
    var accountID: RecordID?
    var onlineOnly = false
    var excluding: RecordID?
    var dismissAfterPick = true
    let select: (CreatorView) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var search = ""
    @State private var rows: [CreatorView] = []
    @State private var page: Int32 = 0
    @State private var hasMore = false
    @State private var busy = true
    @State private var issue: String?
    @State private var revision = 0

    private var query: String { String(search.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(256)) }

    var body: some View {
        List {
            if let issue {
                Text(issue).foregroundStyle(VaultColors.dangerText)
                Button("重试") { revision += 1 }
            }
            if rows.isEmpty && !busy && issue == nil { Text("未找到匹配的博主").foregroundStyle(.secondary) }
            ForEach(rows) { row in
                Button {
                    select(row)
                    if dismissAfterPick { dismiss() }
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        CreatorChipView(session: workspace.session, nickname: row.nickname, avatar: row.avatarURL,
                                        isLocal: row.kind == .local, works: row.totalWorks)
                        VaultFlowLayout {
                            if accountID == nil, workspace.showAccountContext, let account = workspace.account(row.accountID) {
                                VaultAccountBadge(account: account)
                            }
                            if row.state == .unsubscribed || row.isUpstreamUnavailable {
                                CreatorStatusPresentation(row, job: nil).badge
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }.buttonStyle(.plain)
                    .disabled(onlineOnly && (!row.isActiveOnline || row.accountArchivedAt != nil))
            }
            if busy { ProgressView("正在载入博主…") }
            if hasMore && !busy {
                Button("加载更多") { Task { await load(page + 1, for: query) } }
            }
        }
        .navigationTitle("选择博主")
        .searchable(text: $search, prompt: "搜索昵称或抖音号")
        .task(id: SearchScope(text: query, account: accountID, revision: revision)) {
            busy = true
            rows = []
            page = 0
            hasMore = false
            issue = nil
            do { try await Task.sleep(for: .milliseconds(220)) }
            catch { return }
            await load(1, for: query)
        }
    }

    private struct SearchScope: Equatable {
        let text: String
        let account: RecordID?
        let revision: Int
    }

    private func load(_ next: Int32, for text: String) async {
        busy = true
        issue = nil
        defer { if text == query && !Task.isCancelled { busy = false } }
        do {
            let result = try await workspace.session.api.creators(.init(
                accountID: accountID, q: text.isEmpty ? nil : text, kind: onlineOnly ? .remote : .all,
                includeUnsubscribed: true, sort: .nameAsc, page: next, pageSize: 20
            ))
            guard !Task.isCancelled, text == query else { return }
            var ids = Set(rows.map(\.id))
            rows += result.items.filter { $0.id != excluding && ids.insert($0.id).inserted }
            page = result.page
            hasMore = Int64(result.page) * Int64(result.pageSize) < result.total
        } catch {
            if !Task.isCancelled, text == query { issue = vaultErrorMessage(error) }
        }
    }
}

import DyVaultCore
import SwiftUI

struct FollowingCreatorsTabView<Header: View>: View {
    let workspace: VaultWorkspace
    let account: AccountView
    @Binding var checked: Set<String>
    @Binding var busy: Bool
    let openLinkTab: () -> Void
    let linkLocal: (RecordID, String) -> Void
    let handleAccount: () -> Void
    @ViewBuilder let header: Header
    @State private var rows: [FollowingCreatorItem] = []
    @State private var cursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var resetCursor = false
    @State private var loading = false
    @State private var didRequest = false
    @State private var blocked = false
    @State private var privateList = false
    @State private var issue: String?
    @State private var issueCode: String?
    @State private var search = ""
    @State private var sync = true
    @State private var result: CreatorBatchView?

    private let limit = 50
    private static var blockingCodes: Set<String> {
        ["ACCOUNT_SESSION_EXPIRED", "ACCOUNT_VERIFICATION_REQUIRED", "ACCOUNT_IDENTITY_MISSING",
         "ACCOUNT_PAUSED", "ACCOUNT_ARCHIVED", "ACCOUNT_ERROR", "ACCOUNT_UNCONFIGURED",
         "FOLLOWING_LIST_PRIVATE", "UPSTREAM_RATE_LIMITED", "CURSOR_LOOP_DETECTED"]
    }
    private var accountIssue: String? { workspace.creatorAccountIssue(account.id) }
    private var requiresVerification: Bool {
        issueCode == "ACCOUNT_VERIFICATION_REQUIRED" || account.authStatus == .verificationRequired
    }
    private var canLoad: Bool { accountIssue == nil && !blocked && !loading && !busy }
    private var canSync: Bool { accountIssue == nil && !blocked && workspace.writePause == nil }
    private var visible: [FollowingCreatorItem] {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "@"))
        guard !query.isEmpty else { return rows }
        return rows.filter { $0.nickname.localizedCaseInsensitiveContains(query)
            || $0.uniqueID?.localizedCaseInsensitiveContains(query) == true }
    }
    private var selectable: [FollowingCreatorItem] { visible.filter { !$0.alreadySubscribed } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                header
                followingContent
            }.padding()
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            submitControls.padding(.horizontal).padding(.bottom, 8)
        }
        .task(id: accountIssue) { if !didRequest { await load(nil) } }
    }

    @ViewBuilder private var followingContent: some View {
        if requiresVerification {
            VaultNotice(status: .init(issueCode == "ACCOUNT_VERIFICATION_REQUIRED"
                                     ? (issue ?? "账号需要完成验证") : (accountIssue ?? "账号需要完成验证"),
                                     .danger, "person.crop.circle.badge.exclamationmark")) {
                Button("处理账号", action: handleAccount).disabled(busy)
            }
        } else {
            if let notice = issue ?? accountIssue { Text(notice).foregroundStyle(VaultColors.warnText).font(.callout) }
            if privateList { Button("改用主页链接", systemImage: "link", action: openLinkTab) }
            if issueCode == "ACCOUNT_SESSION_EXPIRED" || account.authStatus == .sessionExpired {
                Button("处理账号", systemImage: "person.crop.circle.badge.exclamationmark", action: handleAccount)
                    .disabled(busy)
            }
        }
        if let result {
            Text("已新增 \(result.createdCount) 位 · 恢复 \(result.reactivatedCount) 位 · 已存在 \(result.alreadyExistsCount) 位")
                .font(.callout)
            if result.syncEnqueueError != nil {
                Text("订阅已保存，同步暂未入队，可稍后手动同步。").foregroundStyle(VaultColors.warnText)
            }
            if let first = result.items.first, result.items.count == 1 {
                Button("查看博主") { workspace.router.afterClosingSheet { workspace.router.openCreator(first.id) } }
                    .disabled(busy)
            }
        }
        TextField("筛选已加载关注", text: $search).textFieldStyle(.roundedBorder)
        selectionControls
        LazyVStack(alignment: .leading, spacing: 8) {
            ForEach(visible, id: \.secUID) { row in
                followingRow(row)
            }
            if loading { ProgressView("正在加载关注…") }
            if let cursor, search.isEmpty, issue == nil, !blocked, accountIssue == nil, !busy || loading {
                Color.clear.frame(height: 1).accessibilityHidden(true)
                    .task(id: cursor) { await load(cursor) }
            }
        }
        if let cursor {
            Button("加载更多") { Task { await load(cursor) } }.disabled(!canLoad)
        } else if canLoad && (issue != nil || !didRequest) {
            Button("重新加载关注") {
                resetCursor = false
                usedCursors.removeAll()
                Task { await load(nil) }
            }
        } else if didRequest && rows.isEmpty && issue == nil && !loading {
            Text("没有可导入的关注").foregroundStyle(.secondary)
        }
    }

    private var submitControls: some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle("绑定后立即开始增量同步", isOn: Binding(get: { sync && canSync }, set: { sync = $0 }))
                .disabled(!canSync || busy)
            if sync && canSync && checked.count > 10 {
                Text("所选博主将按账号串行同步，可能需要较长时间。").font(.caption).foregroundStyle(VaultColors.warnText)
            }
            Button("绑定所选 (\(checked.count))", systemImage: "plus", action: submit)
                .buttonStyle(.borderedProminent).disabled(checked.isEmpty || busy)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultGlass(in: .rect(cornerRadius: VaultRadius.lg, style: .continuous),
                    fallbackFill: VaultColors.glassSurfaceSolid)
    }

    private var selectionControls: some View {
        HStack {
            Button("全选当前结果") {
                for row in selectable where checked.count < limit { checked.insert(row.secUID) }
            }.disabled(busy || checked.count >= limit || selectable.isEmpty)
            Button("清空选择") { checked.removeAll() }.disabled(busy || checked.isEmpty)
            Spacer()
            Text("\(checked.count)/\(limit)").vaultNumber(.caption).foregroundStyle(.secondary)
        }.buttonStyle(.bordered)
    }

    private func followingRow(_ row: FollowingCreatorItem) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Toggle(isOn: Binding(
                get: { checked.contains(row.secUID) },
                set: { value in
                    if value && checked.count < limit { checked.insert(row.secUID) }
                    if !value { checked.remove(row.secUID) }
                }
            )) {
                HStack {
                    CreatorAvatarView(session: workspace.session, source: .externalPreview(url: row.avatarPreviewURL),
                                      nickname: row.nickname, size: 40)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(row.nickname.isEmpty ? "未命名博主" : row.nickname).font(.headline)
                        if let handle = row.uniqueID, !handle.isEmpty { Text("@\(handle)").font(.caption).foregroundStyle(.secondary) }
                        VaultFlowLayout {
                            if row.alreadySubscribed { StatusBadge(.init("已订阅", .ok, "checkmark.circle")) }
                            if row.isPrivate || row.isBanned { StatusBadge(.init("主页不可访问", .warn, "lock")) }
                        }
                    }
                }
            }
            .disabled(row.alreadySubscribed || busy || (checked.count >= limit && !checked.contains(row.secUID)))
            if let id = row.localMatchCreatorID, !row.alreadySubscribed {
                Button("绑定同名本地博主", systemImage: "link") { linkLocal(id, row.secUID) }.disabled(busy)
            }
        }.padding(9).vaultCard(radius: VaultRadius.md)
    }

    private func load(_ cursor: String?) async {
        guard canLoad else { return }
        loading = true
        didRequest = true
        issue = nil
        issueCode = nil
        defer { loading = false }
        do {
            let page = try await workspace.session.api.following(account.id, .init(cursor: cursor))
            guard !Task.isCancelled, !blocked else { return }
            if let cursor { usedCursors.insert(cursor) }
            var ids = Set(rows.map(\.secUID))
            rows += page.items.filter { ids.insert($0.secUID).inserted }
            self.cursor = page.hasMore ? page.nextCursor : nil
            if let next = self.cursor, usedCursors.contains(next) {
                recordIssue("CURSOR_LOOP_DETECTED", message: "关注列表的分页游标重复，已停止加载。")
            }
        } catch {
            guard !Task.isCancelled, !blocked else { return }
            let code = creatorErrorCode(error)
            if code == "INVALID_CURSOR", cursor != nil {
                self.cursor = nil
                if !resetCursor {
                    resetCursor = true
                    usedCursors.removeAll()
                    loading = false
                    await load(nil)
                    return
                }
            }
            recordIssue(code, message: vaultErrorMessage(error))
        }
    }

    private func submit() {
        guard !checked.isEmpty, !busy else { return }
        let items = rows.filter { checked.contains($0.secUID) && !$0.alreadySubscribed }
        guard !items.isEmpty, items.count <= limit else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                let value = try await workspace.session.api.createCreatorBatch(.init(
                    accountID: account.id, items: items.map { .init(profile: $0.profile) }, syncNow: sync && canSync
                ))
                result = value
                checked.removeAll()
                await workspace.invalidateCreators(value.items.map(\.id))
                workspace.router.notify(value.syncEnqueueError == nil ? "已保存博主订阅" : "订阅已保存，同步暂未入队",
                                        tone: value.syncEnqueueError == nil ? .ok : .warn)
                rows.removeAll { row in items.contains { $0.secUID == row.secUID } }
            } catch {
                recordIssue(creatorErrorCode(error), message: vaultErrorMessage(error))
            }
        }
    }

    private func recordIssue(_ code: String?, message: String) {
        issue = message
        issueCode = code
        if code == "FOLLOWING_LIST_PRIVATE" { privateList = true }
        if let code, Self.blockingCodes.contains(code) {
            blocked = true
            cursor = nil
        }
    }
}

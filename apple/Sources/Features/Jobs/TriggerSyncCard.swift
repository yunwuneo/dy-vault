import DyVaultCore
import SwiftUI

struct TriggerSyncCard: View {
    let workspace: VaultWorkspace
    @State private var target: RecordID?
    @State private var scope = JobScope.all
    @State private var mode = SyncJobMode.incremental
    @State private var collectionID: RecordID?
    @State private var collections: [CollectionView] = []
    @State private var collectionIssue: String?
    @State private var fetchingCollections = false
    @State private var confirmDeep = false

    private var account: AccountView? {
        if let selected = workspace.session.selectedAccountID { return workspace.account(selected) }
        return workspace.account(target).flatMap { $0.isArchived ? nil : $0 } ?? availableAccounts.first
    }
    private var availableAccounts: [AccountView] { workspace.accounts.filter { !$0.isArchived } }
    private var allAccounts: Bool { workspace.session.selectedAccountID == nil }

    var body: some View {
        ConsolePanel(title: "手动触发同步") {
            if allAccounts && availableAccounts.count > 1 {
                Button("同步全部正常账号", systemImage: "arrow.trianglehead.2.clockwise") { workspace.sync(availableAccounts) }
                    .disabled(workspace.mutationPending || !availableAccounts.contains(where: workspace.canSync))
            }
            if let account {
                if allAccounts {
                    Picker("同步账号", selection: Binding(get: { self.account?.id }, set: { target = $0 })) {
                        ForEach(availableAccounts) { Text($0.displayName).tag(Optional($0.id)) }
                    }
                } else {
                    LabeledContent("同步账号", value: account.displayName)
                }
                Picker("同步范围", selection: $scope) {
                    Text("全部已启用维度").tag(JobScope.all)
                    Text("点赞").tag(JobScope.like)
                    Text("默认收藏").tag(JobScope.bookmark)
                    Text("全部收藏夹").tag(JobScope.collections)
                    Text("单个收藏夹").tag(JobScope.singleCollection)
                }
                if scope == .singleCollection { collectionPicker }
                Picker("同步模式", selection: $mode) {
                    Text("增量同步").tag(SyncJobMode.incremental)
                    Text("深度对账").tag(SyncJobMode.deep)
                }
                .pickerStyle(.segmented)
                if mode == .deep {
                    Text("深度对账会完整遍历列表。取消时跳过本轮失效对账，已归档媒体保留。")
                        .font(.caption).foregroundStyle(VaultColors.warnText)
                }
                if !account.canSync {
                    VaultNotice(status: account.isArchived ? .init("账号已归档", .neutral, "archivebox") : account.authStatus.presentation) {
                        Button("管理账号") { workspace.router.openSettings(.account(account.id)) }
                    }
                }
                Button(submitTitle(account), systemImage: "play") {
                    if mode == .deep { confirmDeep = true }
                    else { submit(account) }
                }
                .buttonStyle(.borderedProminent)
                .disabled(workspace.mutationPending || !workspace.canSync(account) || request(account) == nil)
                SyncCursorsView(cursors: account.syncCursors)
            } else if workspace.accountsLoaded {
                Button("新增账号", systemImage: "plus") { workspace.router.openSettings(.newAccount) }
            } else {
                ProgressView("正在载入账号…")
            }
        }
        .task(id: scope == .singleCollection ? account?.id : nil) {
            collections = []
            collectionID = nil
            collectionIssue = nil
            guard scope == .singleCollection, let id = account?.id else { return }
            let stream = await workspace.session.invalidations.updates()
            await loadCollections(id)
            for await topics in stream where !topics.isDisjoint(with: [.collections, .resync]) {
                await loadCollections(id)
            }
        }
        .confirmationDialog("执行深度对账？", isPresented: $confirmDeep, titleVisibility: .visible) {
            Button("执行深度对账") { if let account { submit(account) } }
            Button("取消", role: .cancel) {}
        } message: {
            Text("将完整遍历选定范围。若取消任务，本轮失效对账将跳过。")
        }
    }

    @ViewBuilder private var collectionPicker: some View {
        if let collectionIssue {
            VaultNotice(collectionIssue)
            Button("重新载入收藏夹") { if let id = account?.id { Task { await loadCollections(id) } } }
        } else if fetchingCollections && collections.isEmpty {
            ProgressView("正在载入收藏夹…")
        } else {
            Picker("收藏夹", selection: $collectionID) {
                Text("选择收藏夹").tag(nil as RecordID?)
                ForEach(collections) { collection in
                    Text(collection.state == .removedFromSource ? "\(collection.name)（已移除）" : collection.name)
                        .tag(Optional(collection.id))
                        .disabled(collection.state == .removedFromSource)
                }
            }
            if !collections.contains(where: { $0.state == .present }) {
                Text("当前账号没有可同步的收藏夹").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
        }
    }

    private func loadCollections(_ id: RecordID) async {
        fetchingCollections = true
        defer { if account?.id == id { fetchingCollections = false } }
        do {
            let result = try await workspace.session.api.collections(accountID: id)
            guard !Task.isCancelled, account?.id == id, scope == .singleCollection else { return }
            collections = result
            collectionIssue = nil
            if !result.contains(where: { $0.id == collectionID && $0.state == .present }) { collectionID = nil }
        } catch {
            if !Task.isCancelled, account?.id == id { collectionIssue = vaultErrorMessage(error) }
        }
    }

    private func submitTitle(_ account: AccountView) -> String {
        if account.canSync && !workspace.canSync(account) { return "列表同步进行中" }
        return mode == .deep ? "确认并执行深度对账" : "执行增量同步"
    }

    private func request(_ account: AccountView) -> JobInput? {
        switch scope {
        case .all: .all(accountID: account.id, mode: mode)
        case .like: .like(accountID: account.id, mode: mode)
        case .bookmark: .bookmark(accountID: account.id, mode: mode)
        case .collections: .collections(accountID: account.id, mode: mode)
        case .singleCollection:
            collectionID.flatMap { id in
                collections.contains { $0.id == id && $0.accountID == account.id && $0.state == .present }
                    ? .singleCollection(accountID: account.id, collectionID: id, mode: mode) : nil
            }
        case .manualURL, .retryDownloads: nil
        }
    }

    private func submit(_ account: AccountView) {
        guard let input = request(account) else { return }
        workspace.submitSync([account]) { _ in input }
    }
}

struct SyncCursorsView: View {
    let cursors: [CursorSummary]

    var body: some View {
        DisclosureGroup("同步进度游标") {
            if cursors.isEmpty {
                Text("尚无同步记录").foregroundStyle(VaultColors.textSecondary)
            }
            ForEach(cursors, id: \.scopeKey) { cursor in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(cursor.scopeKey).font(.caption.monospaced())
                        Spacer()
                        StatusBadge(cursor.backfillCompleted ? .init("已完成", .ok, "checkmark.circle") :
                                        .init("回填中", .progress, "clock.arrow.circlepath"))
                    }
                    LabeledContent("最近增量", value: shortDate(cursor.lastIncrementalAt))
                    LabeledContent("最近深度对账", value: shortDate(cursor.lastDeepSyncAt))
                    if let value = cursor.backfillCursor {
                        Text(value).font(.caption.monospaced()).textSelection(.enabled)
                    }
                }
                .vaultNumber(.caption)
                .padding(.vertical, 6)
            }
        }
    }

    private func shortDate(_ date: Date?) -> String {
        date?.formatted(date: .abbreviated, time: .shortened) ?? "尚无记录"
    }
}

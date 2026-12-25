import DyVaultCore
import SwiftUI

struct CompactQuickSyncStrip: View {
    let workspace: VaultWorkspace
    @State private var showCustomSync = false

    private var availableAccounts: [AccountView] {
        workspace.scopedAccounts.filter { !$0.isArchived }
    }
    private var readyAccounts: [AccountView] {
        availableAccounts.filter(workspace.canSync)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let pause = workspace.writePause {
                StorageMessage(message: pause.message, tone: .warn, icon: "externaldrive.badge.exclamationmark")
            }
            HStack(spacing: 10) {
                Button {
                    workspace.sync(readyAccounts)
                } label: {
                    Label(readyAccounts.count > 1 ? "立即同步全部" : "立即增量同步",
                          systemImage: "arrow.trianglehead.2.clockwise")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .disabled(workspace.mutationPending || workspace.writePause != nil || readyAccounts.isEmpty)

                Button {
                    showCustomSync = true
                } label: {
                    Label("自定义", systemImage: "slider.horizontal.3")
                }
                .buttonStyle(.bordered)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard(radius: VaultRadius.lg)
        .sheet(isPresented: $showCustomSync) {
            NavigationStack {
                ScrollView {
                    TriggerSyncCard(workspace: workspace)
                        .padding()
                }
                .background(VaultColors.vaultCanvas.ignoresSafeArea())
                .navigationTitle("自定义同步")
                #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("完成") { showCustomSync = false }
                    }
                }
            }
            #if os(iOS)
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
            #endif
        }
        .onChange(of: workspace.router.jobRequest, initial: true) {
            if case .triggerCreator = workspace.router.jobRoute {
                showCustomSync = true
            }
        }
    }
}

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
    @State private var routedAccount: RecordID?
    @State private var creatorID: RecordID?
    @State private var creator: CreatorView?
    @State private var creatorIssue: String?
    @State private var creatorPickerPresented = false

    private var account: AccountView? {
        if let routedAccount { return workspace.account(routedAccount) }
        if let selected = workspace.session.selectedAccountID { return workspace.account(selected) }
        return workspace.account(target).flatMap { $0.isArchived ? nil : $0 } ?? availableAccounts.first
    }
    private var availableAccounts: [AccountView] { workspace.accounts.filter { !$0.isArchived } }
    private var allAccounts: Bool { workspace.session.selectedAccountID == nil && routedAccount == nil }
    private var creatorScope: Bool { scope == .creators || scope == .singleCreator }
    private var deepTitle: String { creatorScope ? "深度全量" : "深度对账" }

    private struct CreatorQuery: Equatable {
        let creator: RecordID
        let account: RecordID?
    }

    private var creatorQuery: CreatorQuery? {
        guard scope == .singleCreator, let creatorID else { return nil }
        return .init(creator: creatorID, account: account?.id)
    }

    var body: some View {
        ConsolePanel(title: "手动触发同步") {
            if let pause = workspace.writePause {
                StorageMessage(message: pause.message, tone: .warn, icon: "externaldrive.badge.exclamationmark")
                Button("查看存储") { workspace.router.openSettings(.storage(.overview)) }.buttonStyle(.borderless)
            }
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
                    Section("常规") {
                        Text("全部已启用维度").tag(JobScope.all)
                        Text("点赞").tag(JobScope.like)
                        Text("默认收藏").tag(JobScope.bookmark)
                    }
                    Section("收藏夹") {
                        Text("全部收藏夹").tag(JobScope.collections)
                        Text("单个收藏夹").tag(JobScope.singleCollection)
                    }
                    Section("博主") {
                        Text("全部博主").tag(JobScope.creators)
                        Text("单个博主").tag(JobScope.singleCreator)
                    }
                }
                .pickerStyle(.menu)
                if scope == .singleCollection { collectionPicker }
                if scope == .singleCreator { creatorField(account) }
                Picker("同步模式", selection: $mode) {
                    Text("增量同步").tag(SyncJobMode.incremental)
                    Text(deepTitle).tag(SyncJobMode.deep)
                }
                .pickerStyle(.segmented)
                if mode == .deep {
                    Text(creatorScope ? "深度全量会完整遍历博主作品，请求较多。" : "深度对账会完整遍历列表。取消时跳过本轮失效对账，已归档媒体保留。")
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
        .task(id: workspace.router.jobRequest) {
            let request = workspace.router.jobRoute
            if case .triggerCreator(let accountID, let creatorID) = request {
                routedAccount = accountID
                target = accountID
                scope = .singleCreator
                mode = .incremental
                creator = nil
                creatorIssue = nil
                self.creatorID = creatorID
            } else {
                routedAccount = nil
            }
        }
        .onChange(of: workspace.session.selectedAccountID) { routedAccount = nil }
        .onChange(of: account?.id) {
            if let creator, creator.accountID != account?.id { self.creator = nil; creatorID = nil }
            confirmDeep = false
        }
        .onChange(of: scope) { confirmDeep = false }
        .task(id: creatorQuery) {
            guard let query = creatorQuery else { return }
            let updates = await workspace.session.invalidations.updates()
            await loadCreator(query)
            for await topics in updates where !topics.isDisjoint(with: [.creators, .creator(query.creator), .resync]) {
                await loadCreator(query)
            }
        }
        .sheet(isPresented: $creatorPickerPresented) {
            NavigationStack {
                CreatorPickerSheet(workspace: workspace, accountID: account?.id, onlineOnly: true) { picked in
                    creatorID = picked.id
                    creator = picked
                    creatorIssue = nil
                    confirmDeep = false
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("关闭") { creatorPickerPresented = false } }
                }
            }
            #if os(macOS)
            .frame(minWidth: 420, minHeight: 460)
            #endif
        }
        .confirmationDialog("执行\(deepTitle)？", isPresented: $confirmDeep, titleVisibility: .visible) {
            Button("执行\(deepTitle)") { if let account { submit(account) } }
                .disabled(workspace.mutationPending || account.map { workspace.canSync($0) && request($0) != nil } != true)
            Button("取消", role: .cancel) {}
        } message: {
            Text(creatorScope ? "将完整遍历所选博主的全部作品。此模式请求较多。"
                 : "将完整遍历选定范围。若取消任务，本轮失效对账将跳过。")
        }
    }

    @ViewBuilder private func creatorField(_ account: AccountView) -> some View {
        Button(creator?.nickname ?? "选择博主", systemImage: "person.crop.circle") { creatorPickerPresented = true }
        Text("本地博主绑定抖音主页后可参与同步。")
            .font(.caption).foregroundStyle(VaultColors.textSecondary)
        if let creatorIssue {
            VaultNotice(creatorIssue, tone: .warn)
        } else if creatorID != nil && creator == nil {
            ProgressView("正在载入博主…")
        } else if let creator, !canSelect(creator, for: account) {
            VaultNotice("所选博主当前无法在此账号下同步。", tone: .warn)
        }
    }

    private func canSelect(_ creator: CreatorView, for account: AccountView) -> Bool {
        creator.id == creatorID && creator.accountID == account.id && creator.kind == .online
            && creator.state == .active && !creator.isUpstreamUnavailable
    }

    private func loadCreator(_ query: CreatorQuery) async {
        do {
            let value = try await workspace.session.api.creator(query.creator)
            guard !Task.isCancelled, query == creatorQuery else { return }
            creator = value
            creatorIssue = nil
        } catch {
            guard !Task.isCancelled, query == creatorQuery else { return }
            creator = nil
            creatorIssue = vaultErrorMessage(error)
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
        if workspace.writePause != nil { return "同步已暂停" }
        if account.canSync && !workspace.canSync(account) { return "列表同步进行中" }
        return mode == .deep ? "确认并执行" + deepTitle : "执行增量同步"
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
        case .creators: .creators(accountID: account.id, mode: mode)
        case .singleCreator:
            creator.flatMap { canSelect($0, for: account) ? .singleCreator(accountID: account.id, creatorID: $0.id, mode: mode) : nil }
        case .manualURL, .retryDownloads: nil
        }
    }

    private func submit(_ account: AccountView) {
        guard workspace.canSync(account), let input = request(account) else { return }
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
                        Text(syncCursorTitle(cursor.scopeKey)).font(.caption.monospaced())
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

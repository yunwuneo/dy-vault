import DyVaultCore
import SwiftUI

struct CreatorsView: View {
    let workspace: VaultWorkspace
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.horizontalSizeClass) private var sizeClass
    @AppStorage("dy_vault_creators_group") private var groupByAccount = false
    @State private var segment = Segment.all
    @State private var sort = CreatorSort.lastSyncDesc
    @State private var search = ""
    @State private var items: [CreatorView] = []
    @State private var loading = true
    @State private var issue: String?

    private enum Segment: String, CaseIterable {
        case all = "全部", online = "在线订阅", local = "本地导入", paused = "已暂停", removed = "已移出"

        func matches(_ creator: CreatorView) -> Bool {
            if self == .removed { return creator.state == .unsubscribed }
            guard creator.state == .active else { return false }
            return switch self {
            case .all: true
            case .online: creator.kind == .online && creator.syncEnabled
            case .local: creator.kind == .local
            case .paused: creator.kind == .online && !creator.syncEnabled
            case .removed: false
            }
        }
    }

    private var accountID: RecordID? { workspace.session.selectedAccountID }
    private var canAdd: Bool { workspace.scopedAccounts.contains { !$0.isArchived } }
    private var visible: [CreatorView] {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "@"))
        return items.filter { creator in
            segment.matches(creator) && (query.isEmpty || creator.nickname.localizedCaseInsensitiveContains(query)
                || creator.uniqueID?.localizedCaseInsensitiveContains(query) == true)
        }
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    GlobalBannersView(workspace: workspace)
                    heading
                    filters
                    content(width: geometry.size.width)
                }
                .padding().frame(maxWidth: .infinity, alignment: .leading)
            }
            .refreshable { await load() }
        }
        .task(id: LoadKey(accountID: accountID, sort: sort, epoch: workspace.session.authEpoch,
                          authorized: workspace.authorized)) {
            items = []
            await load()
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            for await topics in updates where !topics.isDisjoint(with: [.creators, .jobs, .accounts, .resync]) {
                await load()
            }
        }
    }

    @State private var loadToken = UUID()

    private struct LoadKey: Equatable {
        let accountID: RecordID?
        let sort: CreatorSort
        let epoch: UInt64
        let authorized: Bool
    }

    private var heading: some View {
        ViewThatFits(in: .horizontal) {
            HStack { title; Spacer(); actions }
            VStack(alignment: .leading, spacing: 10) { title; actions }
        }
    }

    private var title: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("博主").font(.title2.bold())
            Text("\(items.filter(Segment.all.matches).count.formatted()) 位").font(.subheadline).foregroundStyle(.secondary)
        }
    }

    private var actions: some View {
        VaultGlassGroup {
            VaultFlowLayout {
                CreatorSyncMenu(workspace: workspace)
                    .menuStyle(.borderlessButton)
                    .vaultGlass(in: Capsule(style: .continuous), interactive: true)
                Button("添加博主", systemImage: "plus") { workspace.router.sheet = .addCreator }
                    .vaultGlassButton(prominent: true).disabled(!canAdd)
            }
        }
    }

    private var filters: some View {
        VaultFlowLayout(spacing: 10) {
            Picker("账号", selection: Binding(get: { accountID }, set: workspace.chooseAccount)) {
                Text("全部账号").tag(RecordID?.none)
                ForEach(workspace.accounts) { Text($0.displayName).tag(Optional($0.id)) }
            }.pickerStyle(.menu).fixedSize()
            ViewThatFits(in: .horizontal) {
                segmentPicker.pickerStyle(.segmented).fixedSize()
                segmentPicker.pickerStyle(.menu).fixedSize()
            }
            if accountID == nil && workspace.accounts.count > 1 {
                Toggle("按账号分组", isOn: $groupByAccount).toggleStyle(.switch).fixedSize()
            }
            Picker("排序", selection: $sort) {
                ForEach(CreatorSort.allCases, id: \.self) { value in
                    Text(sortTitle(value)).tag(value)
                }
            }.pickerStyle(.menu).fixedSize()
            TextField("搜索昵称或抖音号", text: $search).textFieldStyle(.roundedBorder).frame(idealWidth: 180)
        }
        .padding(10)
        .vaultCard(radius: VaultRadius.lg)
    }

    private var segmentPicker: some View {
        Picker("博主状态", selection: $segment) {
            ForEach(Segment.allCases.filter { $0 != .removed || segment == .removed || items.contains(where: $0.matches) }, id: \.self) {
                Text($0.rawValue).tag($0)
            }
        }
    }

    @ViewBuilder private func content(width: CGFloat) -> some View {
        if let issue {
            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                Button("重试") { Task { await load() } }
            }
        }
        if loading && items.isEmpty {
            LazyVGrid(columns: columns(width)) {
                ForEach(0..<6) { _ in SkeletonBlock(height: 190).vaultCard() }
            }.accessibilityLabel("正在载入博主")
        } else if visible.isEmpty && issue == nil {
            VaultEmptyState(title: items.isEmpty ? "还没有博主" : "当前筛选无结果", icon: "person.crop.rectangle.stack") {
                if !search.isEmpty || segment != .all {
                    Button("清除筛选") { search = ""; segment = .all }
                } else if canAdd { Button("添加博主") { workspace.router.sheet = .addCreator } }
                else if workspace.accounts.isEmpty { Button("添加账号") { workspace.router.openSettings(.newAccount) } }
            }
        } else if accountID == nil && workspace.accounts.count > 1 && groupByAccount {
            let groups = Dictionary(grouping: visible, by: \.accountID)
            ForEach(groups.keys.sorted(), id: \.self) { id in
                if let rows = groups[id] {
                    if let account = workspace.account(id) { VaultAccountBadge(account: account) }
                    else if let first = rows.first { Text(first.accountLabel).font(.headline) }
                    grid(rows, width: width, showAccount: false)
                }
            }
        } else {
            grid(visible, width: width, showAccount: accountID == nil && workspace.showAccountContext)
        }
    }

    private func grid(_ rows: [CreatorView], width: CGFloat, showAccount: Bool) -> some View {
        LazyVGrid(columns: columns(width), alignment: .leading, spacing: 12) {
            ForEach(rows) { CreatorCardView(workspace: workspace, creator: $0, showAccount: showAccount) }
        }
    }

    private func columns(_ width: CGFloat) -> [GridItem] {
        #if os(macOS)
        let limit = 5
        #else
        let limit = 4
        #endif
        let count = sizeClass == .compact || typeSize.isAccessibilitySize ? 1 : min(limit, max(2, Int(width / 300)))
        return Array(repeating: GridItem(.flexible(), spacing: 12, alignment: .top), count: count)
    }

    private func sortTitle(_ sort: CreatorSort) -> String {
        switch sort {
        case .lastSyncDesc: "最近同步"
        case .worksDesc: "归档最多"
        case .nameAsc: "名称"
        case .createdDesc: "最近添加"
        }
    }

    private func load() async {
        guard !Task.isCancelled else { return }
        let token = UUID()
        loadToken = token
        issue = nil
        guard workspace.authorized else {
            items = []
            loading = false
            return
        }
        let query = CreatorQuery(accountID: accountID, includeUnsubscribed: true, sort: sort, pageSize: 100)
        let epoch = workspace.session.authEpoch
        loading = true
        defer { if loadToken == token { loading = false } }
        do {
            var request = query
            var result: [CreatorView] = []
            var ids: Set<RecordID> = []
            while !Task.isCancelled, workspace.authorized, workspace.session.authEpoch == epoch {
                let page = try await workspace.session.api.creators(request)
                guard loadToken == token, accountID == query.accountID, sort == query.sort, !Task.isCancelled else { return }
                result += page.items.filter { ids.insert($0.id).inserted }
                if page.items.isEmpty || Int64(request.page) * Int64(page.pageSize) >= page.total { break }
                request.page += 1
            }
            if !Task.isCancelled, loadToken == token, workspace.authorized, workspace.session.authEpoch == epoch { items = result }
        } catch {
            if !Task.isCancelled, loadToken == token, workspace.authorized, workspace.session.authEpoch == epoch {
                issue = vaultErrorMessage(error)
            }
        }
    }
}

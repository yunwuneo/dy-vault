import DyVaultCore
import SwiftUI

struct CollectionsView: View {
    let workspace: VaultWorkspace
    @Environment(\.horizontalSizeClass) private var sizeClass
    @AppStorage("dy_vault_collections_group") private var groupsByAccount = false
    @State private var scope: Scope = .all
    @State private var search = ""
    @State private var collections: [CollectionView] = []
    @State private var loaded = false
    @State private var issue: String?
    @State private var generation = UUID()

    private enum Scope: String, CaseIterable {
        case all = "全部"
        case present = "源站存在"
        case removed = "已移除快照"
    }

    private var groups: Bool {
        groupsByAccount && workspace.accounts.count > 1 && workspace.session.selectedAccountID == nil
    }

    private var filtered: [CollectionView] {
        let name = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return collections.filter { collection in
            (scope == .all || (scope == .removed) == collection.isRemoved)
                && (name.isEmpty || collection.name.localizedCaseInsensitiveContains(name))
        }
    }

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var hasCompactFilter: Bool {
        scope != .all || groupsByAccount
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: compact ? 10 : 14) {
                    if !compact {
                        GlobalBannersView(workspace: workspace)
                        header
                        filters
                    } else {
                        compactSubtitle
                    }
                    content(columns: columns(for: geometry.size.width))
                }
                .padding(.horizontal, compact ? 12 : 16)
                .padding(.vertical, compact ? 8 : 16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .modifier(CompactSearchModifier(active: compact, text: $search))
            .refreshable { await reload(workspace.session.selectedAccountID) }
        }
        #if os(iOS)
        .navigationBarTitleDisplayMode(compact ? .large : .inline)
        .toolbar {
            if compact {
                ToolbarItemGroup(placement: .primaryAction) {
                    Menu {
                        if workspace.showAccountContext {
                            Menu("账号视角：\(workspace.selectedAccount?.displayName ?? "全部账号")") {
                                Button("全部账号") { workspace.chooseAccount(nil) }
                                ForEach(workspace.accounts) { account in
                                    Button(account.displayName) { workspace.chooseAccount(account.id) }
                                }
                            }
                        }
                        Picker("收藏夹状态", selection: $scope) {
                            ForEach(Scope.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                        }
                        if workspace.accounts.count > 1 && workspace.session.selectedAccountID == nil {
                            Toggle("按账号分组", systemImage: "rectangle.3.group", isOn: $groupsByAccount)
                        }
                    } label: {
                        Image(systemName: hasCompactFilter
                              ? "line.3.horizontal.decrease.circle.fill"
                              : "line.3.horizontal.decrease")
                    }
                    .accessibilityLabel("筛选收藏夹")

                    CollectionSyncMenu(workspace: workspace, iconOnly: true)
                }
            }
        }
        #endif
        .task(id: workspace.session.selectedAccountID) {
            collections = workspace.collections.filter {
                workspace.session.selectedAccountID == nil || workspace.session.selectedAccountID == $0.accountID
            }
            loaded = !collections.isEmpty
            await reload(workspace.session.selectedAccountID)
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            for await topics in updates where topics.contains(.collections) || topics.contains(.resync) {
                await reload(workspace.session.selectedAccountID)
            }
        }
    }

    private var compactSubtitle: some View {
        HStack(spacing: 6) {
            let readOnly = collections.filter { $0.isRemoved || $0.accountArchivedAt != nil }.count
            Text("\(filtered.count.formatted()) 个收藏夹" + (readOnly > 0 ? " · \(readOnly.formatted()) 只读" : ""))
                .vaultNumber(.footnote)
                .foregroundStyle(.secondary)
            if scope != .all {
                Text("· \(scope.rawValue)")
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(VaultColors.accentText)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 2)
    }

    private var header: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text("收藏夹").font(.title2.bold())
                let readOnly = collections.filter { $0.isRemoved || $0.accountArchivedAt != nil }.count
                Text("\(collections.count.formatted()) 个" + (readOnly > 0 ? " · \(readOnly.formatted()) 个只读" : ""))
                    .vaultNumber(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            CollectionSyncMenu(workspace: workspace)
        }
    }

    private var filters: some View {
        ScrollView(.horizontal) {
            VaultGlassGroup(spacing: 8) {
                HStack(spacing: 8) {
                    if workspace.showAccountContext {
                        Menu {
                            Button("全部账号") { workspace.chooseAccount(nil) }
                            ForEach(workspace.accounts) { account in
                                Button(account.displayName) { workspace.chooseAccount(account.id) }
                            }
                        } label: {
                            filterLabel(workspace.selectedAccount?.displayName ?? "全部账号", icon: "person.crop.circle")
                        }
                        .menuStyle(.borderlessButton)
                        .vaultGlass(in: .capsule, interactive: true, fallbackFill: VaultColors.glassSurfaceSolid)
                    }

                    Menu {
                        Picker("收藏夹状态", selection: $scope) {
                            ForEach(Scope.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                        }
                    } label: {
                        filterLabel(scope.rawValue, icon: "line.3.horizontal.decrease")
                    }
                    .menuStyle(.borderlessButton)
                    .vaultGlass(in: .capsule, interactive: true, fallbackFill: VaultColors.glassSurfaceSolid)

                    if workspace.accounts.count > 1, workspace.session.selectedAccountID == nil {
                        Button {
                            groupsByAccount.toggle()
                        } label: {
                            filterLabel("按账号分组", icon: "rectangle.3.group")
                        }
                        .buttonStyle(.plain)
                        .vaultGlass(in: .capsule, tint: groupsByAccount ? VaultColors.accentSoft : nil,
                                    interactive: true,
                                    fallbackFill: groupsByAccount ? VaultColors.accentSoft : VaultColors.glassSurfaceSolid)
                        .accessibilityAddTraits(groupsByAccount ? .isSelected : [])
                    }

                    #if os(macOS)
                    collectionSearchField
                    #else
                    if sizeClass == .regular { collectionSearchField }
                    #endif
                }
            }
            .padding(.horizontal, 2).padding(.vertical, 5)
        }.scrollIndicators(.hidden)
    }

    private var collectionSearchField: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass").font(.caption).foregroundStyle(.secondary)
            TextField("筛选收藏夹名称", text: $search)
                .textFieldStyle(.plain)
                .font(.subheadline)
                .frame(minWidth: 130, maxWidth: 180)
            if !search.isEmpty {
                Button { search = "" } label: {
                    Image(systemName: "xmark.circle.fill").font(.caption).foregroundStyle(.secondary)
                }.buttonStyle(.plain).accessibilityLabel("清除筛选")
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .vaultGlass(in: .capsule, interactive: true, fallbackFill: VaultColors.glassSurfaceSolid)
    }

    private func filterLabel(_ title: String, icon: String) -> some View {
        Label(title, systemImage: icon)
            .font(.subheadline)
            .fixedSize()
            .padding(.horizontal, 10)
            .vaultHitTarget()
    }

    @ViewBuilder private func content(columns: [GridItem]) -> some View {
        if let issue {
            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                Button("重试") { Task { await reload(workspace.session.selectedAccountID) } }
            }
        }
        if !loaded && issue == nil {
            LazyVGrid(columns: columns, spacing: 12) {
                ForEach(0..<8) { _ in
                    VStack(alignment: .leading, spacing: 8) {
                        Color.clear.aspectRatio(1, contentMode: .fit)
                            .overlay { SkeletonBlock(height: 500).frame(maxHeight: .infinity) }.clipped()
                        SkeletonBlock(height: 12).padding(.horizontal, 9)
                        SkeletonBlock(height: 8).frame(maxWidth: 76).padding([.leading, .bottom], 9)
                    }.vaultCard()
                }
            }.accessibilityLabel("正在载入收藏夹")
        } else if loaded && collections.isEmpty {
            VaultEmptyState(title: "尚未同步收藏夹", icon: "folder", description: "同步后在此查看收藏夹。") {
                CollectionSyncMenu(workspace: workspace)
            }
        } else if loaded && filtered.isEmpty {
            VaultEmptyState(title: "没有匹配的收藏夹", icon: "magnifyingglass", description: "调整状态或名称筛选后再试。") {
                Button("重置筛选") { scope = .all; search = "" }
            }
        } else if groups {
            let sections = Dictionary(grouping: filtered, by: \.accountID)
            ForEach(sections.keys.sorted(), id: \.self) { id in
                if let items = sections[id], let first = items.first {
                    CollectionAccountBadge(workspace: workspace, collection: first).accessibilityAddTraits(.isHeader)
                    grid(items, columns: columns, showsAccount: false)
                }
            }
        } else {
            grid(filtered, columns: columns,
                 showsAccount: workspace.showAccountContext && workspace.session.selectedAccountID == nil)
        }
    }

    private func grid(_ items: [CollectionView], columns: [GridItem], showsAccount: Bool) -> some View {
        LazyVGrid(columns: columns, spacing: 12) {
            ForEach(items) { collection in
                CollectionCardView(workspace: workspace, collection: collection, showsAccount: showsAccount)
            }
        }
    }

    private func columns(for width: CGFloat) -> [GridItem] {
        #if os(macOS)
        let count = width >= 1350 ? 5 : width >= 930 ? 4 : 3
        #else
        let count = width >= 900 ? 4 : width >= 640 ? 3 : 2
        #endif
        return Array(repeating: GridItem(.flexible(minimum: 0), spacing: 12, alignment: .top), count: count)
    }

    private func reload(_ account: RecordID?) async {
        let token = UUID()
        generation = token
        do {
            let result = try await workspace.session.api.collections(accountID: account)
            guard !Task.isCancelled, workspace.session.selectedAccountID == account, generation == token else { return }
            collections = result
            loaded = true
            issue = nil
        } catch {
            guard !Task.isCancelled, workspace.session.selectedAccountID == account, generation == token else { return }
            issue = vaultErrorMessage(error)
        }
    }
}

private struct CompactSearchModifier: ViewModifier {
    let active: Bool
    @Binding var text: String

    func body(content: Content) -> some View {
        if active {
            content.searchable(text: $text, prompt: "筛选收藏夹")
        } else {
            content
        }
    }
}

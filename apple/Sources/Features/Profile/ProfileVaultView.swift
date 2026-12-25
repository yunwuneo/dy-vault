#if os(iOS)
import DyVaultCore
import SwiftUI

enum ProfileVaultTab: String, CaseIterable, Identifiable {
    case all = "全部"
    case bookmark = "收藏"
    case like = "喜欢"
    case unavailable = "已失效"

    var id: Self { self }

    var defaultSort: WorkSort {
        self == .unavailable ? .disappearedDesc : .firstSeenDesc
    }
}

struct ProfileVaultView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    let serverName: String
    let zoomNamespace: Namespace.ID
    let onOpenHub: () -> Void
    let onOpenFeed: (PushedFeedRoute) -> Void
    let onOpenAuthor: (AuthorRoute) -> Void
    let onOpenCreator: (RecordID) -> Void
    @Binding var activeWorkID: RecordID?
    @Binding var incomingTab: ProfileVaultTab?
    @Binding var incomingFilter: WorksFilter?

    @State private var selectedTab: ProfileVaultTab = .all
    @State private var selectedCollectionID: RecordID?
    @State private var advancedFilter = WorksFilter()
    @State private var authorName: String?
    @State private var creatorName: String?
    @State private var showFilterSheet = false

    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var total: Int64 = 0
    @State private var loading = true
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var moreIssue: String?
    @State private var generation = UUID()
    @State private var revision = 0
    @State private var newArchiveCount = 0
    @State private var pendingRefresh = false
    @State private var nearBottom = false
    @Namespace private var tabIndicatorNS

    static let zoomPrefix = "profile"

    private var accountID: RecordID? { workspace.session.selectedAccountID }
    private var router: VaultRouter { workspace.router }

    private var hasSpecialSource: Bool {
        selectedTab == .all && [.localImport, .manualURL, .creator].contains(advancedFilter.source)
    }

    private var effectiveFilter: WorksFilter {
        var filter = advancedFilter
        filter.accountID = hasSpecialSource && advancedFilter.source == .localImport ? nil : accountID
        filter.pageSize = 30
        switch selectedTab {
        case .all:
            if ![.localImport, .manualURL, .creator].contains(advancedFilter.source) {
                filter.source = .all
            }
            filter.collectionID = nil
            filter.availability = .all
        case .bookmark:
            if let colID = selectedCollectionID {
                filter.source = .all
                filter.collectionID = colID
                filter.availability = .all
            } else {
                filter.source = .bookmark
                filter.collectionID = nil
                filter.availability = .all
            }
        case .like:
            filter.source = .like
            filter.collectionID = nil
            filter.availability = .all
        case .unavailable:
            filter.source = .all
            filter.collectionID = nil
            if filter.availability == .all || filter.availability == .active {
                filter.availability = .unavailable
            }
        }
        // Only fall back from sourceOrder when invalid for the current dimension/account scope.
        if filter.sort == .sourceOrder,
           filter.sourceOrderIssue(accounts: workspace.accounts.count, accountsLoaded: workspace.accountsLoaded) != nil {
            filter.sort = selectedTab.defaultSort
        }
        if advancedFilter.sort == .firstSeenDesc && selectedTab == .unavailable {
            filter.sort = .disappearedDesc
        }
        return filter
    }

    private var hasAdvancedFilter: Bool {
        advancedFilter.archiveStatus != nil
            || advancedFilter.advancedFilterCount() > 0
            || advancedFilter.sort != selectedTab.defaultSort
            || hasSpecialSource
    }

    private var displayName: String {
        if let account = workspace.selectedAccount {
            return account.displayName
        }
        return serverName.isEmpty ? "我的归档库" : serverName
    }

    private var criticalIssueText: String? {
        if workspace.storageOffline { return "媒体库离线 · 点击排查" }
        if workspace.writePause == .storageUnavailable(readOnly: true) { return "媒体库为只读 · 点击查看" }
        if let worst = workspace.accountWithWorstStatus, worst.authStatus.severity >= 3 {
            return "\(worst.displayName) \(worst.authStatus.presentation.title) · 点击处理"
        }
        return nil
    }

    private var lastSyncSubtitle: String {
        if let lastSync = workspace.stats?.lastSyncAt {
            return "\(serverName) · \(lastSync.formatted(.relative(presentation: .named)))"
        }
        return serverName
    }

    private var summarySubtitle: String {
        let sizeText = workspace.stats.map { VaultFormat.bytes($0.totalSizeBytes) } ?? "—"
        return "离线归档库 · 共占用 \(sizeText)"
    }

    private var syncTargets: [AccountView] {
        workspace.scopedAccounts.filter { !$0.isArchived }
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(spacing: 0, pinnedViews: [.sectionHeaders]) {
                    profileHeader
                        .padding(.horizontal, 16)
                        .padding(.top, 12)
                        .padding(.bottom, 18)

                    Section {
                        gridSection
                            .frame(maxWidth: .infinity, minHeight: 340, alignment: .top)
                            .contentShape(.rect)
                            .simultaneousGesture(
                                DragGesture(minimumDistance: 28)
                                    .onEnded { value in
                                        handleHorizontalTabSwipe(value)
                                    }
                            )
                    } header: {
                        stickyTabHeader
                    }
                }
            }
            .background(VaultColors.vaultCanvas.ignoresSafeArea())
            .scrollIndicators(.hidden)
            .onScrollGeometryChange(for: Bool.self) { geo in
                geo.contentSize.height - geo.visibleRect.maxY <= 520
            } action: { _, close in
                nearBottom = close
            }
            .task(id: nearBottom && moreIssue == nil ? nextCursor : nil) {
                if nearBottom && moreIssue == nil {
                    await loadMore()
                }
            }
            .refreshable {
                await refresh()
            }
            .onChange(of: activeWorkID) { _, newID in
                guard let newID, items.contains(where: { $0.id == newID }) else { return }
                withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                    reader.scrollTo(newID, anchor: .center)
                }
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if workspace.showAccountContext {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Button {
                            workspace.chooseAccount(nil)
                        } label: {
                            if accountID == nil { Label("全部账号", systemImage: "checkmark") }
                            else { Text("全部账号") }
                        }
                        Divider()
                        ForEach(workspace.accounts) { account in
                            Button {
                                workspace.chooseAccount(account.id)
                            } label: {
                                if accountID == account.id {
                                    Label(account.displayName, systemImage: "checkmark")
                                } else {
                                    Text(account.displayName)
                                }
                            }
                        }
                    } label: {
                        HStack(spacing: 4) {
                            Text(workspace.selectedAccount?.displayName ?? "全部账号")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(VaultColors.textPrimary)
                                .lineLimit(1)
                            Image(systemName: "chevron.down")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(VaultColors.textSecondary)
                        }
                    }
                    .accessibilityLabel("切换账号视角")
                }
            }

            ToolbarItemGroup(placement: .topBarTrailing) {
                Menu {
                    Button("单链归档", systemImage: "link.badge.plus") {
                        router.openIngest()
                    }
                    Button("本地导入", systemImage: "square.and.arrow.down") {
                        router.navigate(.imports)
                    }
                    Button("添加博主", systemImage: "person.badge.plus") {
                        router.sheet = .addCreator
                    }
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(VaultColors.textPrimary)
                }
                .accessibilityLabel("归档与添加")

                Button(action: onOpenHub) {
                    Image(systemName: "line.3.horizontal")
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(VaultColors.textPrimary)
                }
                .accessibilityLabel("工作台与设置")
            }
        }
        .sheet(isPresented: $showFilterSheet) {
            AdvancedFilterSheet(
                filter: $advancedFilter,
                authorName: $authorName,
                creatorName: $creatorName,
                workspace: workspace,
                fixedCreator: false,
                includeSortAndArchive: true,
                destination: selectedTab == .unavailable ? .unavailable : .library
            )
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .task(id: LoadKey(filter: effectiveFilter, epoch: workspace.session.authEpoch, revision: revision)) {
            await refresh()
        }
        .onChange(of: incomingTab, initial: true) { _, tab in
            guard let tab else { return }
            selectedTab = tab
            incomingTab = nil
        }
        .onChange(of: incomingFilter, initial: true) { _, incoming in
            guard let incoming else { return }
            advancedFilter = incoming
            selectedCollectionID = incoming.collectionID
            incomingFilter = nil
        }
        .onChange(of: accountID) { _, newAccountID in
            if let colID = selectedCollectionID,
               let col = workspace.collections.first(where: { $0.id == colID }),
               let newAccountID, col.accountID != newAccountID {
                selectedCollectionID = nil
            }
        }
        .onChange(of: workspace.collections) { _, cols in
            if let colID = selectedCollectionID, !cols.contains(where: { $0.id == colID }) {
                selectedCollectionID = nil
            }
        }
        .task {
            let events = await workspace.session.sse.updates()
            for await update in events {
                guard !Task.isCancelled else { return }
                if case .event(.workArchived) = update {
                    newArchiveCount += 1
                    pendingRefresh = true
                }
            }
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            for await topics in updates {
                guard !Task.isCancelled else { return }
                if topics.contains(.resync) || topics.contains(.library) {
                    pendingRefresh = true
                }
            }
        }
    }

    private struct LoadKey: Equatable {
        let filter: WorksFilter
        let epoch: UInt64
        let revision: Int
    }

    // Strict 3-layer minimal header
    private var profileHeader: some View {
        VStack(alignment: .leading, spacing: 14) {
            // Layer 1: 64pt badge + name + 1 line subtitle
            HStack(spacing: 14) {
                ZStack {
                    Circle()
                        .fill(VaultColors.vaultCard)
                        .overlay(Circle().strokeBorder(VaultColors.borderDefault, lineWidth: 1))
                    if let account = workspace.selectedAccount,
                       let initial = account.displayName.trimmingCharacters(in: .whitespacesAndNewlines).first {
                        Text(String(initial))
                            .font(.system(size: 24, weight: .semibold))
                            .foregroundStyle(VaultColors.textPrimary)
                    } else {
                        Image(systemName: "shield.checkered")
                            .font(.system(size: 24, weight: .medium))
                            .foregroundStyle(VaultColors.textPrimary)
                    }
                }
                .frame(width: 64, height: 64)
                .accessibilityHidden(true)

                VStack(alignment: .leading, spacing: 4) {
                    Text(displayName)
                        .font(.system(size: 20, weight: .bold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .lineLimit(1)
                    Text(lastSyncSubtitle)
                        .font(.system(size: 13))
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }

            // Layer 2: max 2 lines summary or clickable critical warning
            if let warning = criticalIssueText {
                Button {
                    if workspace.storageOffline || workspace.writePause == .storageUnavailable(readOnly: true) {
                        router.openSettings(.storage(.overview))
                    } else if let worst = workspace.accountWithWorstStatus {
                        router.openSettings(.account(worst.id))
                    }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "exclamationmark.triangle")
                            .font(.caption)
                        Text(warning)
                            .font(.subheadline)
                            .lineLimit(2)
                    }
                    .foregroundStyle(VaultColors.warnText)
                }
                .buttonStyle(.plain)
            } else {
                Text(summarySubtitle)
                    .vaultNumber(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
                    .lineLimit(2)
            }

            // Layer 3: tabular-nums metrics row + 1 subtle full-width button
            HStack(spacing: 22) {
                statItem(value: workspace.stats?.archivedWorks ?? workspace.stats?.totalWorks ?? 0, label: "归档")
                statItem(value: workspace.stats?.totalCollections ?? Int64(workspace.collections.count), label: "收藏夹")
                statItem(value: workspace.stats?.unavailableWorks ?? 0, label: "已留存")
                Spacer(minLength: 0)
            }

            primaryActionButton
        }
    }

    private func statItem(value: Int64, label: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text(value.formatted())
                .vaultNumber(.system(size: 17, weight: .bold))
                .foregroundStyle(VaultColors.textPrimary)
            Text(label)
                .font(.system(size: 12))
                .foregroundStyle(VaultColors.textSecondary)
        }
    }

    @ViewBuilder private var primaryActionButton: some View {
        if workspace.accounts.isEmpty {
            Button {
                router.openSettings(.newAccount)
            } label: {
                Text("添加账号")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(VaultColors.textPrimary)
                    .frame(maxWidth: .infinity)
                    .frame(height: 38)
                    .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .strokeBorder(VaultColors.borderDefault, lineWidth: 1)
                    )
            }
            .buttonStyle(.plain)
        } else if syncTargets.count > 1 {
            Menu {
                let ready = syncTargets.filter(workspace.canSync)
                Button("同步全部可用账号（\(ready.count.formatted())）") { workspace.sync(ready) }
                    .disabled(ready.isEmpty)
                Divider()
                ForEach(syncTargets) { account in
                    Button(account.displayName) { workspace.sync([account]) }
                        .disabled(!workspace.canSync(account))
                }
            } label: {
                syncButtonLabel
            }
            .disabled(workspace.mutationPending || workspace.writePause != nil)
        } else {
            Button {
                if let account = syncTargets.first { workspace.sync([account]) }
            } label: {
                syncButtonLabel
            }
            .buttonStyle(.plain)
            .disabled(workspace.mutationPending || !(syncTargets.first.map(workspace.canSync) ?? false))
        }
    }

    private var syncButtonLabel: some View {
        Text(workspace.scopedJobs.isEmpty ? "立即同步" : workspace.syncLabel)
            .vaultNumber(.subheadline.weight(.semibold))
            .foregroundStyle(VaultColors.textPrimary)
            .frame(maxWidth: .infinity)
            .frame(height: 38)
            .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(VaultColors.borderDefault, lineWidth: 1)
            )
    }

    private var stickyTabHeader: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                HStack(spacing: 0) {
                    ForEach(ProfileVaultTab.allCases) { tab in
                        let selected = selectedTab == tab
                        Button {
                            withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                                selectedTab = tab
                            }
                        } label: {
                            VStack(spacing: 8) {
                                Text(tab.rawValue)
                                    .font(.system(size: 14, weight: selected ? .semibold : .regular))
                                    .foregroundStyle(selected ? VaultColors.textPrimary : VaultColors.textSecondary)
                                    .lineLimit(1)
                                if selected {
                                    Capsule()
                                        .fill(VaultColors.textPrimary)
                                        .frame(width: 24, height: 2)
                                        .matchedGeometryEffect(id: "profileTabUnderline", in: tabIndicatorNS)
                                } else {
                                    Color.clear.frame(width: 24, height: 2)
                                }
                            }
                            .frame(maxWidth: .infinity)
                            .padding(.top, 10)
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(selected ? [.isSelected] : [])
                    }
                }

                Button {
                    showFilterSheet = true
                } label: {
                    Image(systemName: "slider.horizontal.3")
                        .font(.system(size: 15, weight: hasAdvancedFilter ? .semibold : .regular))
                        .foregroundStyle(hasAdvancedFilter ? VaultColors.textPrimary : VaultColors.textSecondary)
                        .frame(width: 44, height: 40)
                        .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("高级筛选")
            }
            .padding(.horizontal, 6)

            Divider().overlay(VaultColors.borderSubtle)

            if selectedTab == .bookmark {
                collectionStrip
            }

            if hasAdvancedFilter {
                activeFilterStrip
            }

            if pendingRefresh {
                Button {
                    pendingRefresh = false
                    newArchiveCount = 0
                    revision += 1
                } label: {
                    Text(newArchiveCount > 0 ? "有 \(newArchiveCount.formatted()) 条新归档 · 点击刷新" : "作品库有更新 · 点击刷新")
                        .vaultNumber(.caption.weight(.medium))
                        .foregroundStyle(VaultColors.textPrimary)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 7)
                        .background(VaultColors.surfaceElevated)
                }
                .buttonStyle(.plain)
            }
        }
        .background(VaultColors.vaultCanvas)
    }

    private var collectionStrip: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                collectionPill(
                    title: "默认收藏",
                    readOnly: false,
                    selected: selectedCollectionID == nil
                ) {
                    selectedCollectionID = nil
                }

                ForEach(workspace.collections) { collection in
                    collectionPill(
                        title: collection.name,
                        readOnly: collection.state == .removedFromSource || collection.accountArchivedAt != nil,
                        selected: selectedCollectionID == collection.id
                    ) {
                        selectedCollectionID = collection.id
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
        }
        .scrollIndicators(.hidden)
        .background(VaultColors.vaultCanvas)
    }

    private func collectionPill(title: String, readOnly: Bool, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                if readOnly {
                    Image(systemName: "archivebox")
                        .font(.system(size: 11))
                        .foregroundStyle(selected ? VaultColors.ctaForeground.opacity(0.65) : VaultColors.textTertiary)
                }
                Text(title)
                    .font(.system(size: 13, weight: selected ? .semibold : .regular))
                    .lineLimit(1)
            }
            .foregroundStyle(selected ? VaultColors.ctaForeground : VaultColors.textPrimary)
            .padding(.horizontal, 12)
            .frame(height: 30)
            .background(selected ? VaultColors.ctaFill : VaultColors.vaultCard, in: .capsule)
            .overlay(
                Capsule()
                    .strokeBorder(selected ? Color.clear : VaultColors.borderDefault, lineWidth: 0.5)
            )
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }

    private var activeFilterStrip: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                if hasSpecialSource {
                    Button {
                        advancedFilter.source = .all
                    } label: {
                        HStack(spacing: 4) {
                            Text(advancedFilter.source.title)
                            Image(systemName: "xmark")
                                .font(.system(size: 10, weight: .semibold))
                        }
                        .font(.caption.weight(.medium))
                        .foregroundStyle(VaultColors.textPrimary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(VaultColors.surfaceElevated, in: .capsule)
                        .overlay(Capsule().strokeBorder(VaultColors.borderDefault, lineWidth: 0.5))
                    }
                    .buttonStyle(.plain)
                }
                Button {
                    advancedFilter = WorksFilter()
                    authorName = nil
                    creatorName = nil
                } label: {
                    HStack(spacing: 4) {
                        Text("清除筛选")
                        Image(systemName: "xmark")
                            .font(.system(size: 10, weight: .semibold))
                    }
                    .font(.caption.weight(.medium))
                    .foregroundStyle(VaultColors.textPrimary)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(VaultColors.surfaceElevated, in: .capsule)
                    .overlay(Capsule().strokeBorder(VaultColors.borderDefault, lineWidth: 0.5))
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
        }
        .scrollIndicators(.hidden)
    }

    @ViewBuilder private var gridSection: some View {
        if loading && items.isEmpty {
            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                ForEach(0..<12, id: \.self) { _ in
                    Color.clear
                        .aspectRatio(3.0 / 4.0, contentMode: .fit)
                        .overlay { VaultColors.mediaPlaceholder }
                }
            }
        } else if let issue, items.isEmpty {
            VStack(spacing: 12) {
                Text(issue)
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
                Button("重试") { revision += 1 }
                    .buttonStyle(.bordered)
            }
            .padding(.vertical, 56)
            .frame(maxWidth: .infinity)
        } else if items.isEmpty {
            VStack(spacing: 10) {
                Image(systemName: selectedTab == .unavailable ? "checkmark.shield" : "play.square.stack")
                    .font(.system(size: 32, weight: .light))
                    .foregroundStyle(VaultColors.textTertiary)
                Text(selectedTab == .unavailable ? "暂无失效作品" : "暂无作品")
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
            }
            .padding(.vertical, 64)
            .frame(maxWidth: .infinity)
        } else {
            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                ForEach(items) { work in
                    CompactWorkTileView(
                        workspace: workspace,
                        work: work,
                        cornerRadius: 0,
                        onTap: { openFeed(anchor: work.id) },
                        onOpenDetail: { router.showWork(work.id, seed: feedSeed(anchor: work.id)) },
                        onOpenAuthor: { route in openAuthor(route) }
                    )
                    .id(work.id)
                    .matchedTransitionSource(id: "\(Self.zoomPrefix)-\(work.id)", in: zoomNamespace)
                }
            }

            if loadingMore {
                ProgressView()
                    .tint(VaultColors.textSecondary)
                    .padding(.vertical, 20)
            } else if moreIssue != nil && nextCursor != nil {
                Button("重试加载更多") { Task { await loadMore() } }
                    .font(.footnote)
                    .foregroundStyle(VaultColors.textSecondary)
                    .padding(.vertical, 16)
            } else if nextCursor == nil {
                Text("共 \(total.formatted()) 条")
                    .vaultNumber(.caption)
                    .foregroundStyle(VaultColors.textTertiary)
                    .padding(.vertical, 20)
            }
        }
    }

    private var gridColumns: [GridItem] {
        Array(repeating: GridItem(.flexible(minimum: 0), spacing: 1.5), count: 3)
    }

    private func handleHorizontalTabSwipe(_ value: DragGesture.Value) {
        guard value.startLocation.x >= 24 else { return }
        let dx = value.translation.width
        let dy = value.translation.height
        guard abs(dx) > 54, abs(dx) > abs(dy) * 1.5 else { return }
        let tabs = ProfileVaultTab.allCases
        guard let currentIndex = tabs.firstIndex(of: selectedTab) else { return }
        let nextIndex = dx < 0 ? currentIndex + 1 : currentIndex - 1
        guard tabs.indices.contains(nextIndex) else { return }
        withAnimation(reduceMotion ? nil : VaultMotion.snap) {
            selectedTab = tabs[nextIndex]
        }
    }

    private func openAuthor(_ route: AuthorRoute) {
        onOpenAuthor(route)
    }

    private func contextTitleForCurrentTab() -> String {
        if selectedTab == .bookmark, let colID = selectedCollectionID,
           let name = workspace.collections.first(where: { $0.id == colID })?.name {
            return name
        }
        return selectedTab.rawValue
    }

    private func feedSeed(anchor: RecordID) -> FeedSeed {
        FeedSeed(
            filter: effectiveFilter,
            initialItems: items,
            anchorWorkID: anchor,
            nextCursor: nextCursor,
            totalCount: total,
            allAccountsCount: workspace.accounts.count
        )
    }

    private func openFeed(anchor: RecordID) {
        onOpenFeed(PushedFeedRoute(
            seed: feedSeed(anchor: anchor),
            contextTitle: contextTitleForCurrentTab(),
            zoomSourcePrefix: Self.zoomPrefix
        ))
    }

    private func refresh() async {
        guard !Task.isCancelled else { return }
        let target = effectiveFilter
        let token = UUID()
        generation = token
        loading = true
        loadingMore = false
        issue = nil
        moreIssue = nil
        defer { if generation == token { loading = false } }
        do {
            let query = try target.validatedQuery(allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            try Task.checkCancellation()
            guard effectiveFilter == target, generation == token else { return }
            items = result.items
            total = result.total
            nextCursor = result.nextCursor
            usedCursors = []
            pendingRefresh = false
            newArchiveCount = 0
        } catch {
            guard !Task.isCancelled, effectiveFilter == target, generation == token else { return }
            let message = vaultErrorMessage(error)
            if items.isEmpty {
                issue = message
            } else {
                router.notify(message, tone: .danger)
            }
        }
    }

    private func loadMore() async {
        guard !loading, !loadingMore, let cursor = nextCursor, !usedCursors.contains(cursor) else { return }
        let target = effectiveFilter
        let token = generation
        loadingMore = true
        moreIssue = nil
        defer { if generation == token { loadingMore = false } }
        do {
            let query = try target.validatedQuery(pagination: .cursor(cursor), allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, generation == token, effectiveFilter == target else { return }
            usedCursors.insert(cursor)
            var seen = Set(items.map(\.id))
            items.append(contentsOf: result.items.filter { seen.insert($0.id).inserted })
            total = result.total
            nextCursor = result.nextCursor.flatMap { usedCursors.contains($0) ? nil : $0 }
        } catch {
            if !Task.isCancelled, generation == token { moreIssue = vaultErrorMessage(error) }
        }
    }
}
#endif

import DyVaultCore
import SwiftUI

struct LibraryView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let destination: VaultDestination
    var collectionHeader: CollectionLibraryHeader?
    var creatorHeader: CreatorLibraryHeader?
    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var total: Int64 = 0
    @State private var busy = true
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var moreIssue: String?
    @State private var generation = UUID()
    @State private var revision = 0
    @State private var newArchives: Set<RecordID> = []
    @State private var firstVisibleID: RecordID?
    @State private var offset: CGFloat = 0
    @State private var shownFilter: WorksFilter?
    @State private var pendingRefresh = false
    @State private var nearBottom = false
    @State private var showCompactFilters = false

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var isCreatorPage: Bool {
        if case .creator = destination { return true }
        return false
    }

    private var hasCompactFilterActive: Bool {
        filter.archiveStatus != nil
            || filter.sort != destination.defaultWorksFilter.sort
            || filter.advancedFilterCount(creatorPage: isCreatorPage) > 0
    }

    private var router: VaultRouter { workspace.router }
    private var session: VaultSession { workspace.session }
    private var filter: WorksFilter {
        var value = router.destination == destination
            ? router.worksFilter(accountID: session.selectedAccountID) : destination.defaultWorksFilter
        switch destination {
        case .creator(let id):
            value.creatorID = id
            value.accountID = nil
        case .collection(let id):
            if value.collectionID != id {
                value = destination.defaultWorksFilter
            }
            value.collectionID = id
            value.accountID = nil
        case .unavailable:
            if [.all, .active].contains(value.availability) {
                value.availability = .unavailable
            }
        default:
            break
        }
        if value.sort == .sourceOrder,
           value.sourceOrderIssue(accounts: workspace.accounts.count, accountsLoaded: workspace.accountsLoaded) != nil {
            value.sort = destination == .unavailable ? .disappearedDesc : .firstSeenDesc
        }
        return value
    }

    var body: some View {
        @Bindable var router = router
        GeometryReader { geometry in
            ScrollViewReader { reader in
                VStack(spacing: 0) {
                    WorkFiltersBar(workspace: workspace, destination: destination, availableWidth: geometry.size.width,
                                   filter: Binding(get: { filter }, set: router.updateLibraryFilter),
                                   authorName: $router.libraryAuthorName, creatorName: $router.libraryCreatorName, reset: resetFilters)
                    if !newArchives.isEmpty || pendingRefresh {
                        Button(newArchives.isEmpty ? "作品库有更新 · 点击刷新"
                               : "有 \(newArchives.count.formatted()) 条新归档作品 · 点击刷新",
                               systemImage: "arrow.up.circle") {
                            revision += 1
                            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
                                reader.scrollTo("library-top", anchor: .top)
                            }
                        }
                        .vaultGlassButton()
                        .padding(.top, 3)
                        .padding(.bottom, 4)
                    }
                    ScrollView {
                        VStack(alignment: .leading, spacing: compact ? 10 : 14) {
                            if !compact {
                                GlobalBannersView(workspace: workspace)
                            }
                            if let collectionHeader {
                                collectionHeader.content(total: total, feedButton: feedButton).id("library-top")
                            } else if let creatorHeader {
                                creatorHeader.content(total: total, feedButton: feedButton).id("library-top")
                            } else {
                                header.id("library-top")
                            }
                            content(columns: gridColumns(geometry.size.width))
                        }
                        .padding(.horizontal, geometry.size.width < 600 ? 12 : 20)
                        .padding(.vertical, compact ? 6 : 10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .scrollEdgeEffectStyle(.soft, for: .top)
                    .scrollPosition(id: $firstVisibleID, anchor: .top)
                    .onScrollGeometryChange(for: CGFloat.self) { value in
                        value.contentOffset.y + value.contentInsets.top
                    } action: { _, new in offset = new }
                    .onScrollGeometryChange(for: Bool.self) { geometry in
                        geometry.contentSize.height - geometry.visibleRect.maxY <= 480
                    } action: { _, close in nearBottom = close }
                    .task(id: nearBottom && moreIssue == nil ? nextCursor : nil) {
                        if nearBottom && moreIssue == nil { await loadMore() }
                    }
                    .refreshable {
                        await refresh()
                        if let collectionHeader { await collectionHeader.refresh() }
                        if let creatorHeader { await creatorHeader.refresh() }
                    }
                }
                .onChange(of: router.feedReturn?.anchorWorkID, initial: true) {
                    guard let result = router.feedReturn, result.filter == filter else { return }
                    restore(result, reader: reader)
                }
                .onChange(of: router.feedRequest) {
                    if router.destination == destination, let anchor = firstVisibleID ?? items.first?.id { openFeed(anchor) }
                }
            }
        }
        #if os(iOS)
        .navigationBarTitleDisplayMode(destination == .library ? .large : .inline)
        .toolbar {
            if compact {
                if destination == .library && workspace.showAccountContext && filter.source != .localImport {
                    ToolbarItem(placement: .topBarLeading) {
                        Button {
                            workspace.router.sheet = .accounts
                        } label: {
                            HStack(spacing: 4) {
                                Image(systemName: workspace.selectedAccount == nil ? "person.2" : "person.crop.circle.fill")
                                Text(workspace.selectedAccount?.displayName ?? "全部账号")
                                    .font(.subheadline)
                                    .lineLimit(1)
                            }
                        }
                        .accessibilityLabel("切换账号视角")
                    }
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    Button {
                        if let anchor = firstVisibleID ?? items.first?.id { openFeed(anchor) }
                    } label: {
                        Image(systemName: "play.rectangle.on.rectangle.fill")
                    }
                    .disabled(items.isEmpty || filter != shownFilter)
                    .accessibilityLabel("沉浸式刷库")

                    Button {
                        showCompactFilters = true
                    } label: {
                        Image(systemName: hasCompactFilterActive
                              ? "line.3.horizontal.decrease.circle.fill"
                              : "line.3.horizontal.decrease")
                    }
                    .accessibilityLabel("筛选与排序")

                    if destination == .library {
                        Button {
                            router.openIngest()
                        } label: {
                            Image(systemName: "plus")
                        }
                        .accessibilityLabel("单链归档")
                    }
                }
            }
        }
        .sheet(isPresented: $showCompactFilters) {
            AdvancedFilterSheet(
                filter: Binding(get: { filter }, set: router.updateLibraryFilter),
                authorName: $router.libraryAuthorName,
                creatorName: $router.libraryCreatorName,
                workspace: workspace,
                fixedCreator: isCreatorPage,
                includeSortAndArchive: true,
                destination: destination
            )
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        #endif
        .task(id: LoadScope(filter: filter, destination: destination, epoch: session.authEpoch, revision: revision)) {
            await refresh()
        }
        .task {
            let events = await session.sse.updates()
            for await update in events {
                guard !Task.isCancelled else { return }
                if case .event(.workArchived(let work)) = update {
                    newArchives.insert(work.workID)
                    if offset <= 300 && router.sheet == nil {
                        if !pendingRefresh { revision += 1 }
                        pendingRefresh = true
                    }
                }
            }
        }
        .task {
            let updates = await session.invalidations.updates()
            for await updates in updates {
                guard !Task.isCancelled else { return }
                if updates.contains(.resync) {
                    if router.sheet == nil { await refresh() } else { pendingRefresh = true }
                } else if updates.contains(.library) || (updates.contains(.downloads) && updates.contains(where: {
                    if case .work(let id) = $0 { return items.contains { $0.id == id } }
                    return false
                })) {
                    if offset <= 300 && router.sheet == nil && newArchives.isEmpty { await refresh() }
                    else { pendingRefresh = true }
                }
            }
        }
    }

    private struct LoadScope: Equatable {
        let filter: WorksFilter
        let destination: VaultDestination
        let epoch: UInt64
        let revision: Int
    }

    private var title: String {
        switch destination {
        case .unavailable: "已失效专区"
        case .collection(let id): workspace.collections.first { $0.id == id }?.name ?? "收藏夹"
        default: "作品库"
        }
    }

    @ViewBuilder private var header: some View {
        if compact {
            HStack(spacing: 8) {
                HStack(spacing: 4) {
                    Text("\(total.formatted()) 条作品")
                    if destination == .library, filter.availability == .all, filter.advancedFilterCount() == 0,
                       filter.q == nil, filter.source == .all, filter.archiveStatus == nil, let stats = workspace.stats,
                       stats.accountID == filter.accountID {
                        Text("· " + VaultFormat.bytes(stats.totalSizeBytes))
                    }
                }
                .vaultNumber(.footnote)
                .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                if let stats = workspace.stats, let failed = stats.byArchiveStatus["failed"], failed > 0 {
                    Button { changeArchive(.failed) } label: {
                        Text("\(failed.formatted()) 失败")
                            .vaultNumber(.caption2.weight(.semibold))
                            .foregroundStyle(VaultColors.dangerText)
                            .padding(.horizontal, 8).padding(.vertical, 3)
                            .background(VaultColors.dangerBg, in: .capsule)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 2)
        } else {
            ViewThatFits(in: .horizontal) {
                HStack { summary; Spacer(); feedButton; archiveActions }.fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 8) {
                    HStack { summary; Spacer(); feedButton }
                    archiveActions
                }
            }
        }
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.title2.bold())
            HStack {
                Text("\(total.formatted()) 条作品")
                if destination == .library, filter.availability == .all, filter.advancedFilterCount() == 0,
                   filter.q == nil, filter.source == .all, filter.archiveStatus == nil, let stats = workspace.stats,
                   stats.accountID == filter.accountID {
                    Text("· " + VaultFormat.bytes(stats.totalSizeBytes))
                }
            }.vaultNumber(.subheadline).foregroundStyle(.secondary)
        }
    }

    private var feedButton: some View {
        Button {
            if let anchor = firstVisibleID ?? items.first?.id { openFeed(anchor) }
        } label: {
            ViewThatFits(in: .horizontal) {
                Label("沉浸式刷库", systemImage: "play.rectangle.on.rectangle.fill")
                Label("刷库", systemImage: "play.rectangle.on.rectangle.fill")
            }
        }
        .vaultGlassButton(prominent: true)
        .disabled(items.isEmpty || filter != shownFilter)
    }

    @ViewBuilder private var archiveActions: some View {
        if case .collection = destination {} else if let stats = workspace.stats {
            VaultGlassGroup(spacing: 8) {
                HStack(spacing: 8) {
                    let processing = [ArchiveStatus.pending, .downloading, .partial]
                    let count = processing.reduce(Int64(0)) { $0 + (stats.byArchiveStatus[$1.rawValue] ?? 0) }
                    if count > 0 {
                        Menu("\(count.formatted()) 项处理中") {
                            ForEach(processing, id: \.self) { status in
                                Button(status.presentation.title) { changeArchive(status) }
                            }
                        }.menuStyle(.borderlessButton)
                    }
                    if let failed = stats.byArchiveStatus["failed"], failed > 0 {
                        Button { changeArchive(.failed) } label: {
                            Text("\(failed.formatted()) 项失败")
                                .vaultNumber(.caption.weight(.semibold))
                                .foregroundStyle(VaultColors.dangerText)
                                .padding(.horizontal, 10).padding(.vertical, 5)
                                .background(VaultColors.dangerBg, in: .capsule)
                                .overlay { Capsule().strokeBorder(VaultColors.dangerBorder, lineWidth: 0.75) }
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    @ViewBuilder private func content(columns: [GridItem]) -> some View {
        if busy && (items.isEmpty || shownFilter != filter) {
            LazyVGrid(columns: columns, spacing: 2) {
                ForEach(0..<12) { _ in
                    Color.clear.aspectRatio(3.0 / 4.0, contentMode: .fit)
                        .overlay { SkeletonBlock(height: 500, radius: compact ? 0 : 2).frame(maxHeight: .infinity) }.clipped()
                }
            }.accessibilityLabel("正在载入作品")
        } else if filter.source == .localImport && filter.accountID != nil {
            VaultEmptyState(title: "本地导入作品没有抖音账号归属", icon: "person.crop.circle.badge.questionmark") {
                Button("查看全部账号的本地导入") { workspace.chooseAccount(nil) }
                Button("查看当前账号的全部作品", action: resetFilters)
            }
        } else if let issue, items.isEmpty {
            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) { Button("重试") { revision += 1 } }
        } else if items.isEmpty {
            emptyState
        } else {
            if let issue { VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) { Button("重试") { revision += 1 } } }
            LazyVGrid(columns: columns, spacing: 2) {
                ForEach(items) { work in
                    CompactWorkTileView(
                        workspace: workspace,
                        work: work,
                        cornerRadius: compact ? 0 : 2,
                        onTap: { openFeed(work.id) },
                        onOpenDetail: { router.showWork(work.id, seed: seed(work.id)) }
                    )
                }
            }.scrollTargetLayout()
            footer
        }
    }

    private var emptyState: some View {
        var baseline = destination.defaultWorksFilter
        baseline.accountID = filter.accountID
        baseline.pageSize = filter.pageSize
        baseline.sort = filter.sort
        return Group {
            if filter != baseline {
                VaultEmptyState(title: "没有匹配的作品", icon: "magnifyingglass", description: "调整筛选或搜索词后再试。") {
                    Button("重置筛选", action: resetFilters)
                }
            } else if destination == .unavailable {
                VaultEmptyState(title: "目前还没有失效作品", icon: "checkmark.shield",
                                description: "源站删除、设私密或消失的作品将在这里显示。", tone: .preserved)
            } else if case .creator = destination {
                VaultEmptyState(title: "该博主暂无归档作品", icon: "person.crop.rectangle.stack")
            } else if case .collection = destination {
                VaultEmptyState(title: "收藏夹暂无归档作品", icon: "folder")
            } else {
                VaultEmptyState(title: "档案库还是空的", icon: "play.square.stack", description: "同步或导入作品后在此查看。") {
                    if workspace.accounts.isEmpty {
                        Button("添加账号") { router.openSettings(.newAccount) }
                    } else {
                        Button("前往同步") { router.openJobs(.overview) }
                    }
                    Button("单链归档") { router.sheet = .ingest }
                    Button("本地导入") { router.navigate(.imports) }
                }
            }
        }
    }

    private var footer: some View {
        HStack {
            Menu("每页 \(filter.pageSize) 条") {
                ForEach([24, 48, 96], id: \.self) { size in
                    Button("\(size) 条") {
                        var value = filter
                        value.pageSize = size
                        router.updateLibraryFilter(value)
                    }
                }
            }.menuStyle(.borderlessButton).fixedSize()
            Spacer(minLength: 8)
            if loadingMore { ProgressView("正在加载更多…").controlSize(.small) }
            else if nextCursor != nil {
                Button(moreIssue == nil ? "加载更多" : "重试加载更多") { Task { await loadMore() } }
                    .buttonStyle(.bordered)
                    .help(moreIssue ?? "")
            } else { Text("共 \(total.formatted()) 条").vaultNumber(.footnote).foregroundStyle(.secondary) }
        }.padding(.vertical, 10)
    }

    private func gridColumns(_ width: CGFloat) -> [GridItem] {
        #if os(macOS)
        let count = width >= 1800 ? 6 : width >= 1400 ? 5 : width >= 1050 ? 4 : 3
        #else
        let count = width >= 1200 ? 5 : width >= 900 ? 4 : 3
        #endif
        return Array(repeating: GridItem(.flexible(minimum: 0), spacing: 2), count: count)
    }

    private func resetFilters() {
        var value = destination.defaultWorksFilter
        value.pageSize = filter.pageSize
        router.updateLibraryFilter(value)
    }

    private func changeArchive(_ status: ArchiveStatus) {
        var value = filter
        value.archiveStatus = status
        router.updateLibraryFilter(value)
    }

    private func refresh() async {
        guard !Task.isCancelled else { return }
        let target = filter
        let token = UUID()
        generation = token
        busy = true
        loadingMore = false
        issue = nil
        moreIssue = nil
        let seenArchives = newArchives
        defer { if generation == token { busy = false } }
        do {
            let query = try target.validatedQuery(allAccountsCount: workspace.accounts.count)
            let result = try await session.api.works(query)
            try Task.checkCancellation()
            guard filter == target, generation == token else { return }
            let changed = shownFilter != target
            items = result.items
            total = result.total
            nextCursor = result.nextCursor
            usedCursors = []
            shownFilter = target
            newArchives.subtract(seenArchives)
            pendingRefresh = false
            if changed { firstVisibleID = items.first?.id }
        } catch {
            guard !Task.isCancelled, filter == target, generation == token else { return }
            if shownFilter != target { items = []; total = 0; nextCursor = nil }
            issue = vaultErrorMessage(error)
            pendingRefresh = false
        }
    }

    private func loadMore() async {
        guard !busy, !loadingMore, filter == shownFilter, let cursor = nextCursor, !usedCursors.contains(cursor) else { return }
        let target = filter
        let token = generation
        loadingMore = true
        moreIssue = nil
        defer { if generation == token { loadingMore = false } }
        do {
            let query = try target.validatedQuery(pagination: .cursor(cursor), allAccountsCount: workspace.accounts.count)
            let result = try await session.api.works(query)
            guard !Task.isCancelled, generation == token, filter == target else { return }
            usedCursors.insert(cursor)
            var ids = Set(items.map(\.id))
            items.append(contentsOf: result.items.filter { ids.insert($0.id).inserted })
            total = result.total
            nextCursor = result.nextCursor.flatMap { usedCursors.contains($0) ? nil : $0 }
        } catch {
            if !Task.isCancelled, generation == token { moreIssue = vaultErrorMessage(error) }
        }
    }

    private func seed(_ id: RecordID) -> FeedSeed? {
        guard shownFilter == filter, items.contains(where: { $0.id == id }) else { return nil }
        return .init(filter: filter, initialItems: items, anchorWorkID: id, nextCursor: nextCursor,
                     totalCount: total, allAccountsCount: workspace.accounts.count)
    }

    private func openFeed(_ id: RecordID) {
        if let seed = seed(id) { router.showFeed(seed) }
    }

    private func restore(_ result: FeedSeed, reader: ScrollViewProxy) {
        generation = UUID()
        busy = false
        loadingMore = false
        shownFilter = result.filter
        items = result.initialItems
        nextCursor = result.nextCursor
        total = result.totalCount
        firstVisibleID = result.anchorWorkID
        Task { @MainActor in
            await Task.yield()
            guard router.feedReturn?.anchorWorkID == result.anchorWorkID, filter == result.filter else { return }
            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
                reader.scrollTo(result.anchorWorkID, anchor: .top)
            }
        }
    }
}

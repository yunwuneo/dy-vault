import DyVaultCore
import SwiftUI

struct CreatorDetailView: View {
    let workspace: VaultWorkspace
    let creatorID: RecordID
    var onOpenFeed: ((PushedFeedRoute) -> Void)? = nil
    var onOpenAuthor: ((AuthorRoute) -> Void)? = nil
    var zoomNamespace: Namespace.ID? = nil
    var activeWorkID: Binding<RecordID?>? = nil

    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var creator: CreatorView?
    @State private var issue: String?
    @State private var missing = false
    @State private var bind: CreatorBindRequest?
    private var router: VaultRouter { workspace.router }
    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private struct LoadScope: Equatable {
        let creatorID: RecordID
        let epoch: UInt64
        let authorized: Bool
    }

    var body: some View {
        Group {
            if let creator {
                #if os(iOS)
                if compact {
                    CreatorCompactProfileBody(
                        workspace: workspace,
                        creator: creator,
                        zoomNamespace: zoomNamespace,
                        activeWorkID: activeWorkID,
                        onOpenFeed: onOpenFeed,
                        onOpenAuthor: onOpenAuthor,
                        refreshCreator: load
                    )
                    .id(creator.id)
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        if let issue {
                            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                                Button("重试") { Task { await load() } }
                            }.padding()
                        }
                    }
                } else {
                    desktopBody(creator)
                }
                #else
                desktopBody(creator)
                #endif
            } else if let issue {
                VaultEmptyState(title: missing ? "找不到该博主" : "无法载入博主", icon: "person.crop.circle.badge.questionmark",
                                description: issue) {
                    Button("返回博主列表") { router.navigate(.creators) }
                    if !missing { Button("重试") { Task { await load() } } }
                }
            } else {
                ProgressView("正在载入博主…")
            }
        }
        .navigationTitle(compact ? "" : (creator?.displayName ?? "博主"))
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .task(id: LoadScope(creatorID: creatorID, epoch: workspace.session.authEpoch, authorized: workspace.authorized)) {
            guard workspace.authorized else {
                creator = nil
                issue = nil
                missing = false
                bind = nil
                return
            }
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.creators, .creator(creatorID), .accounts, .resync]) {
                await load()
            }
        }
        .onChange(of: router.creatorBindRequest, initial: true) { openBindIfRequested() }
        .sheet(item: $bind, onDismiss: router.completeSheetDismissal) { request in
            if let creator {
                BindCreatorSheet(workspace: workspace, creator: creator, initialText: request.text)
                    .overlay(alignment: compact ? .top : .bottomTrailing) { ToastOverlay(router: router) }
            }
        }
    }

    private func desktopBody(_ creator: CreatorView) -> some View {
        LibraryView(workspace: workspace, destination: .creator(creatorID),
                    creatorHeader: .init(workspace: workspace, creator: creator, refresh: load))
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if let issue {
                    VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                        Button("重试") { Task { await load() } }
                    }.padding()
                }
            }
    }

    private func openBindIfRequested() {
        guard creator?.kind == .local, let request = router.creatorBindRequest, request.id == creatorID else { return }
        router.creatorBindRequest = nil
        bind = request
    }

    private func load() async {
        guard workspace.authorized, !Task.isCancelled else { return }
        let epoch = workspace.session.authEpoch
        do {
            let value = try await workspace.session.api.creator(creatorID)
            guard !Task.isCancelled, workspace.authorized, workspace.session.authEpoch == epoch else { return }
            if value.state == .merged, let target = value.mergedIntoCreatorID, target != creatorID {
                router.replaceWithCreator(from: creatorID, to: target)
                router.notify("此博主已合并，已打开目标博主")
                return
            }
            creator = value
            issue = nil
            missing = false
            openBindIfRequested()
        } catch {
            guard !Task.isCancelled, workspace.authorized, workspace.session.authEpoch == epoch else { return }
            if case .api(404, _, _, _, _) = error as? DyVaultError {
                creator = nil
                missing = true
            }
            issue = vaultErrorMessage(error)
        }
    }
}

#if os(iOS)
private struct CreatorCompactProfileBody: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    let creator: CreatorView
    let zoomNamespace: Namespace.ID?
    let activeWorkID: Binding<RecordID?>?
    let onOpenFeed: ((PushedFeedRoute) -> Void)?
    let onOpenAuthor: ((AuthorRoute) -> Void)?
    let refreshCreator: () async -> Void

    @State private var selectedTab: CreatorTab = .works
    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var total: Int64 = 0
    @State private var loading = true
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var moreIssue: String?
    @State private var nearBottom = false
    @State private var generation = UUID()
    @Namespace private var localZoomNS
    @Namespace private var tabIndicatorNS

    private var zoomPrefix: String { "creator-\(creator.id)" }

    private enum CreatorTab: String, CaseIterable, Identifiable {
        case works = "作品"
        case unavailable = "已失效"
        var id: Self { self }
    }

    private var availableTabs: [CreatorTab] {
        creator.unavailableWorks > 0 ? [.works, .unavailable] : [.works]
    }

    private var filter: WorksFilter {
        var value = WorksFilter()
        value.creatorID = creator.id
        value.availability = selectedTab == .unavailable ? .unavailable : .all
        value.sort = selectedTab == .unavailable ? .disappearedDesc : .firstSeenDesc
        value.pageSize = 30
        return value
    }

    private var gridColumns: [GridItem] {
        Array(repeating: GridItem(.flexible(minimum: 0), spacing: 1.5), count: 3)
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(spacing: 0, pinnedViews: [.sectionHeaders]) {
                    CreatorDetailHeaderView(
                        workspace: workspace,
                        creator: creator,
                        total: total,
                        feedButton: Button {
                            if let first = items.first { openFeed(anchor: first.id) }
                        } label: {
                            Text("沉浸刷库")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(VaultColors.ctaForeground)
                                .frame(maxWidth: .infinity)
                                .frame(height: 38)
                                .background(VaultColors.ctaFill, in: .rect(cornerRadius: 10, style: .continuous))
                        }
                        .buttonStyle(.plain)
                        .disabled(items.isEmpty),
                        onStartFeed: {
                            if let first = items.first { openFeed(anchor: first.id) }
                        }
                    )
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 16)

                    Section {
                        gridContent
                            .frame(maxWidth: .infinity, minHeight: 340, alignment: .top)
                            .contentShape(.rect)
                            .simultaneousGesture(
                                DragGesture(minimumDistance: 28)
                                    .onEnded { value in
                                        handleHorizontalTabSwipe(value)
                                    }
                            )
                    } header: {
                        tabBar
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
                if nearBottom && moreIssue == nil { await loadMore() }
            }
            .refreshable {
                await refreshCreator()
                await loadWorks()
            }
            .task(id: filter) {
                await loadWorks()
            }
            .onChange(of: creator.unavailableWorks) { _, count in
                if count == 0 && selectedTab == .unavailable {
                    selectedTab = .works
                }
            }
            .onChange(of: activeWorkID?.wrappedValue) { _, newID in
                guard let newID, items.contains(where: { $0.id == newID }) else { return }
                withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                    reader.scrollTo(newID, anchor: .center)
                }
            }
        }
    }

    private var tabBar: some View {
        VStack(spacing: 0) {
            HStack(spacing: 24) {
                ForEach(availableTabs) { tab in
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
                            if selected {
                                Capsule()
                                    .fill(VaultColors.textPrimary)
                                    .frame(width: 24, height: 2)
                                    .matchedGeometryEffect(id: "creatorTabUnderline", in: tabIndicatorNS)
                            } else {
                                Color.clear.frame(width: 24, height: 2)
                            }
                        }
                        .padding(.top, 10)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(selected ? [.isSelected] : [])
                }
                Spacer()
            }
            .padding(.horizontal, 16)
            Divider().overlay(VaultColors.borderSubtle)
        }
        .background(VaultColors.vaultCanvas)
    }

    @ViewBuilder private var gridContent: some View {
        if loading && items.isEmpty {
            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                ForEach(0..<9, id: \.self) { _ in
                    Color.clear
                        .aspectRatio(3.0 / 4.0, contentMode: .fit)
                        .overlay { VaultColors.mediaPlaceholder }
                }
            }
        } else if let issue, items.isEmpty {
            VStack(spacing: 10) {
                Text(issue).font(.subheadline).foregroundStyle(VaultColors.textSecondary)
                Button("重试") { Task { await loadWorks() } }.buttonStyle(.bordered)
            }
            .padding(.vertical, 48)
            .frame(maxWidth: .infinity)
        } else if items.isEmpty {
            VStack(spacing: 8) {
                Image(systemName: selectedTab == .unavailable ? "checkmark.shield" : "play.square.stack")
                    .font(.system(size: 28, weight: .light))
                    .foregroundStyle(VaultColors.textTertiary)
                Text(selectedTab == .unavailable ? "暂无失效作品" : "暂无归档作品")
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
            }
            .padding(.vertical, 56)
            .frame(maxWidth: .infinity)
        } else {
            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                ForEach(items) { work in
                    let tile = CompactWorkTileView(
                        workspace: workspace,
                        work: work,
                        cornerRadius: 0,
                        onTap: { openFeed(anchor: work.id) },
                        onOpenDetail: { workspace.router.showWork(work.id, seed: feedSeed(anchor: work.id)) },
                        onOpenAuthor: onOpenAuthor
                    )
                    .id(work.id)
                    if let zoomNamespace {
                        tile.matchedTransitionSource(id: "\(zoomPrefix)-\(work.id)", in: zoomNamespace)
                    } else {
                        tile.matchedTransitionSource(id: "\(zoomPrefix)-\(work.id)", in: localZoomNS)
                    }
                }
            }
            if loadingMore {
                ProgressView().tint(VaultColors.textSecondary).padding(.vertical, 16)
            } else if moreIssue != nil && nextCursor != nil {
                Button("重试加载更多") { Task { await loadMore() } }
                    .font(.footnote)
                    .foregroundStyle(VaultColors.textSecondary)
                    .padding(.vertical, 16)
            }
        }
    }

    private func handleHorizontalTabSwipe(_ value: DragGesture.Value) {
        guard availableTabs.count > 1, value.startLocation.x >= 24 else { return }
        let dx = value.translation.width
        let dy = value.translation.height
        guard abs(dx) > 54, abs(dx) > abs(dy) * 1.5 else { return }
        guard let idx = availableTabs.firstIndex(of: selectedTab) else { return }
        let next = dx < 0 ? idx + 1 : idx - 1
        guard availableTabs.indices.contains(next) else { return }
        withAnimation(reduceMotion ? nil : VaultMotion.snap) {
            selectedTab = availableTabs[next]
        }
    }

    private func feedSeed(anchor: RecordID) -> FeedSeed {
        FeedSeed(
            filter: filter,
            initialItems: items,
            anchorWorkID: anchor,
            nextCursor: nextCursor,
            totalCount: total,
            allAccountsCount: workspace.accounts.count
        )
    }

    private func openFeed(anchor: RecordID) {
        let seed = feedSeed(anchor: anchor)
        if let onOpenFeed {
            onOpenFeed(PushedFeedRoute(
                seed: seed,
                contextTitle: creator.displayName,
                zoomSourcePrefix: zoomNamespace == nil ? nil : zoomPrefix
            ))
        } else {
            workspace.router.showFeed(seed)
        }
    }

    private func loadWorks() async {
        let target = filter
        let token = UUID()
        generation = token
        loading = true
        issue = nil
        moreIssue = nil
        defer { if generation == token { loading = false } }
        do {
            let query = try target.validatedQuery(allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, generation == token, filter == target else { return }
            items = result.items
            total = result.total
            nextCursor = result.nextCursor
            usedCursors = []
        } catch {
            guard !Task.isCancelled, generation == token else { return }
            issue = vaultErrorMessage(error)
        }
    }

    private func loadMore() async {
        guard !loading, !loadingMore, let cursor = nextCursor, !usedCursors.contains(cursor) else { return }
        let target = filter
        let token = generation
        loadingMore = true
        moreIssue = nil
        defer { if generation == token { loadingMore = false } }
        do {
            let query = try target.validatedQuery(pagination: .cursor(cursor), allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, generation == token, filter == target else { return }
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

extension CreatorBindRequest: Identifiable {}

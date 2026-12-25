#if os(iOS)
import DyVaultCore
import SwiftUI

struct LibrarySearchTabView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    @Binding var queryText: String
    let zoomNamespace: Namespace.ID
    @Binding var activeWorkID: RecordID?
    let onOpenFeed: (PushedFeedRoute) -> Void
    let onOpenAuthor: (AuthorRoute) -> Void
    let onOpenCollection: (RecordID) -> Void

    @State private var submittedQuery = ""
    @State private var selectedType: WorkType?
    @State private var unavailableOnly = false
    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var total: Int64 = 0
    @State private var loading = false
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var nearBottom = false
    @State private var searchGeneration = UUID()

    static let zoomPrefix = "search"

    private var activeFilter: WorksFilter {
        var filter = WorksFilter()
        filter.accountID = workspace.session.selectedAccountID
        let trimmed = submittedQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        filter.q = trimmed.isEmpty ? nil : trimmed
        filter.workType = selectedType
        filter.availability = unavailableOnly ? .unavailable : .all
        filter.sort = unavailableOnly ? .disappearedDesc : .firstSeenDesc
        filter.pageSize = 30
        return filter
    }

    private var hasQuery: Bool {
        !submittedQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || selectedType != nil
            || unavailableOnly
    }

    private var gridColumns: [GridItem] {
        Array(repeating: GridItem(.flexible(minimum: 0), spacing: 1.5), count: 3)
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if !hasQuery {
                        quickBrowseSection
                    } else {
                        if selectedType != nil || unavailableOnly {
                            activeChipsBar
                        }

                        if loading && items.isEmpty {
                            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                                ForEach(0..<12, id: \.self) { _ in
                                    Color.clear
                                        .aspectRatio(3.0 / 4.0, contentMode: .fit)
                                        .overlay { VaultColors.mediaPlaceholder }
                                }
                            }
                        } else if let issue, items.isEmpty {
                            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                                Button("重试") { Task { await runSearch() } }
                            }
                            .padding(16)
                        } else if items.isEmpty {
                            VStack(spacing: 12) {
                                Image(systemName: "magnifyingglass")
                                    .font(.system(size: 32, weight: .light))
                                    .foregroundStyle(VaultColors.textTertiary)
                                Text("没有找到相关作品")
                                    .font(.subheadline)
                                    .foregroundStyle(VaultColors.textSecondary)
                                Button("清除搜索") {
                                    queryText = ""
                                    submittedQuery = ""
                                    selectedType = nil
                                    unavailableOnly = false
                                }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                            }
                            .padding(.vertical, 64)
                            .frame(maxWidth: .infinity)
                        } else {
                            HStack {
                                Text("\(total.formatted()) 条结果")
                                    .vaultNumber(.caption)
                                    .foregroundStyle(VaultColors.textSecondary)
                                Spacer()
                            }
                            .padding(.horizontal, 16)
                            .padding(.vertical, 8)

                            LazyVGrid(columns: gridColumns, spacing: 1.5) {
                                ForEach(items) { work in
                                    CompactWorkTileView(
                                        workspace: workspace,
                                        work: work,
                                        cornerRadius: 0,
                                        onTap: {
                                            onOpenFeed(PushedFeedRoute(
                                                seed: feedSeed(anchor: work.id),
                                                contextTitle: searchContextTitle,
                                                zoomSourcePrefix: Self.zoomPrefix
                                            ))
                                        },
                                        onOpenDetail: { workspace.router.showWork(work.id, seed: feedSeed(anchor: work.id)) },
                                        onOpenAuthor: onOpenAuthor
                                    )
                                    .id(work.id)
                                    .matchedTransitionSource(id: "\(Self.zoomPrefix)-\(work.id)", in: zoomNamespace)
                                }
                            }

                            if loadingMore {
                                ProgressView()
                                    .tint(VaultColors.textSecondary)
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 18)
                            }
                        }
                    }
                }
            }
            .background(VaultColors.vaultCanvas.ignoresSafeArea())
            .scrollIndicators(.hidden)
            .navigationTitle("搜索")
            .navigationBarTitleDisplayMode(.large)
            .onScrollGeometryChange(for: Bool.self) { geo in
                geo.contentSize.height - geo.visibleRect.maxY <= 520
            } action: { _, close in
                nearBottom = close
            }
            .task(id: nearBottom && hasQuery ? nextCursor : nil) {
                if nearBottom && hasQuery {
                    await loadMore()
                }
            }
            .onSubmit(of: .search) {
                submittedQuery = queryText
            }
            .task(id: queryText) {
                let trimmed = queryText.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty {
                    submittedQuery = ""
                    return
                }
                do { try await Task.sleep(for: .milliseconds(260)) } catch { return }
                guard !Task.isCancelled else { return }
                submittedQuery = trimmed
            }
            .task(id: activeFilter) {
                guard hasQuery else {
                    items = []
                    total = 0
                    nextCursor = nil
                    usedCursors = []
                    issue = nil
                    return
                }
                await runSearch()
            }
            .onChange(of: activeWorkID) { _, newID in
                guard let newID, items.contains(where: { $0.id == newID }) else { return }
                withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                    reader.scrollTo(newID, anchor: .center)
                }
            }
        }
    }

    private var searchContextTitle: String {
        let trimmed = submittedQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { return trimmed }
        if unavailableOnly { return "已失效" }
        if let selectedType { return selectedType.presentation.title }
        return "搜索结果"
    }

    private var activeChipsBar: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 8) {
                if let type = selectedType {
                    removableChip(type.presentation.title) { selectedType = nil }
                }
                if unavailableOnly {
                    removableChip("已失效") { unavailableOnly = false }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
        }
        .scrollIndicators(.hidden)
    }

    private func removableChip(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Text(title)
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .semibold))
            }
            .font(.caption.weight(.medium))
            .foregroundStyle(VaultColors.textPrimary)
            .padding(.horizontal, 12)
            .frame(height: 30)
            .background(VaultColors.surfaceElevated, in: .capsule)
            .overlay(Capsule().strokeBorder(VaultColors.borderDefault, lineWidth: 0.5))
        }
        .buttonStyle(.plain)
    }

    private var quickBrowseSection: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScrollView(.horizontal) {
                HStack(spacing: 10) {
                    quickPill("视频", icon: "play") {
                        unavailableOnly = false
                        selectedType = .video
                    }
                    quickPill("图文", icon: "photo.on.rectangle") {
                        unavailableOnly = false
                        selectedType = .imageAlbum
                    }
                    quickPill("实况", icon: "livephoto") {
                        unavailableOnly = false
                        selectedType = .liveAlbum
                    }
                    quickPill("已失效", icon: "shield.checkered") {
                        selectedType = nil
                        unavailableOnly = true
                    }
                }
                .padding(.horizontal, 16)
            }
            .scrollIndicators(.hidden)
            .padding(.top, 8)

            if !workspace.collections.isEmpty {
                let topCollections = workspace.collections
                    .sorted { lhs, rhs in
                        if lhs.archivedWorks != rhs.archivedWorks {
                            return lhs.archivedWorks > rhs.archivedWorks
                        }
                        return lhs.name < rhs.name
                    }
                VStack(alignment: .leading, spacing: 0) {
                    Text("常用收藏夹")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(VaultColors.textSecondary)
                        .padding(.horizontal, 16)
                        .padding(.bottom, 10)

                    ForEach(topCollections) { collection in
                        Button {
                            onOpenCollection(collection.id)
                        } label: {
                            VStack(spacing: 0) {
                                HStack(spacing: 12) {
                                    Image(systemName: collection.state == .removedFromSource ? "archivebox" : "folder")
                                        .font(.subheadline)
                                        .foregroundStyle(VaultColors.textSecondary)
                                        .frame(width: 22)
                                    Text(collection.name)
                                        .font(.subheadline)
                                        .foregroundStyle(VaultColors.textPrimary)
                                        .lineLimit(1)
                                    Spacer(minLength: 8)
                                    Text(collection.archivedWorks.formatted())
                                        .vaultNumber(.caption)
                                        .foregroundStyle(VaultColors.textTertiary)
                                    Image(systemName: "chevron.right")
                                        .font(.caption2.weight(.semibold))
                                        .foregroundStyle(VaultColors.textTertiary)
                                }
                                .padding(.horizontal, 16)
                                .padding(.vertical, 13)
                                .contentShape(.rect)

                                Divider()
                                    .overlay(VaultColors.borderSubtle)
                                    .padding(.leading, 50)
                            }
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    private func quickPill(_ title: String, icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .medium))
                Text(title)
                    .font(.subheadline.weight(.medium))
            }
            .foregroundStyle(VaultColors.textPrimary)
            .padding(.horizontal, 14)
            .frame(height: 36)
            .background(VaultColors.vaultCard, in: .capsule)
            .overlay(Capsule().strokeBorder(VaultColors.borderDefault, lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    private func runSearch() async {
        let token = UUID()
        searchGeneration = token
        loading = true
        issue = nil
        defer { if searchGeneration == token { loading = false } }
        do {
            let query = try activeFilter.validatedQuery(allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, searchGeneration == token else { return }
            items = result.items
            total = result.total
            nextCursor = result.nextCursor
            usedCursors = []
        } catch {
            if !Task.isCancelled, searchGeneration == token {
                issue = vaultErrorMessage(error)
            }
        }
    }

    private func loadMore() async {
        guard !loadingMore, let cursor = nextCursor, !usedCursors.contains(cursor) else { return }
        let token = searchGeneration
        loadingMore = true
        defer { loadingMore = false }
        do {
            let query = try activeFilter.validatedQuery(pagination: .cursor(cursor), allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, searchGeneration == token else { return }
            usedCursors.insert(cursor)
            var seen = Set(items.map(\.id))
            items.append(contentsOf: result.items.filter { seen.insert($0.id).inserted })
            total = result.total
            nextCursor = result.nextCursor.flatMap { usedCursors.contains($0) ? nil : $0 }
        } catch {
            if !Task.isCancelled { workspace.router.notify(vaultErrorMessage(error), tone: .danger) }
        }
    }

    private func feedSeed(anchor: RecordID) -> FeedSeed {
        .init(
            filter: activeFilter,
            initialItems: items,
            anchorWorkID: anchor,
            nextCursor: nextCursor,
            totalCount: total,
            allAccountsCount: workspace.accounts.count
        )
    }
}
#endif

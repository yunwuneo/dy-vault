#if os(iOS)
import DyVaultCore
import SwiftUI

struct LibrarySearchTabView: View {
    let workspace: VaultWorkspace
    @Binding var queryText: String
    @State private var submittedQuery = ""
    @State private var selectedType: WorkType?
    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var total: Int64 = 0
    @State private var loading = false
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var searchGeneration = UUID()

    private var activeFilter: WorksFilter {
        var filter = WorksFilter()
        filter.accountID = workspace.session.selectedAccountID
        let trimmed = submittedQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        filter.q = trimmed.isEmpty ? nil : trimmed
        filter.workType = selectedType
        return filter
    }

    private var hasQuery: Bool {
        !submittedQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || selectedType != nil
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if !hasQuery {
                    quickBrowseSection
                } else if loading && items.isEmpty {
                    ProgressView("正在搜索…")
                        .frame(maxWidth: .infinity)
                        .padding(.top, 48)
                } else if let issue, items.isEmpty {
                    VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                        Button("重试") { Task { await runSearch() } }
                    }
                } else if items.isEmpty {
                    VaultEmptyState(
                        title: "没有找到相关作品",
                        icon: "magnifyingglass",
                        description: "试试更换关键词、作者昵称或话题标签。"
                    ) {
                        Button("清除搜索") {
                            queryText = ""
                            submittedQuery = ""
                            selectedType = nil
                        }
                    }
                    .padding(.top, 24)
                } else {
                    HStack {
                        if let type = selectedType {
                            Button {
                                selectedType = nil
                            } label: {
                                HStack(spacing: 4) {
                                    Text(typeTitle(type))
                                    Image(systemName: "xmark.circle.fill")
                                }
                                .font(.caption.weight(.semibold))
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(VaultColors.accentSoft, in: .capsule)
                                .foregroundStyle(VaultColors.accentText)
                            }
                            .buttonStyle(.plain)
                        }
                        Text("找到 \(total.formatted()) 条作品")
                            .vaultNumber(.subheadline)
                            .foregroundStyle(.secondary)
                        Spacer()
                        if let first = items.first {
                            Button("沉浸刷库", systemImage: "play.rectangle.on.rectangle.fill") {
                                workspace.router.showFeed(feedSeed(anchor: first.id))
                            }
                            .font(.subheadline.weight(.medium))
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                        }
                    }

                    LazyVGrid(columns: [
                        GridItem(.flexible(minimum: 0), spacing: 10),
                        GridItem(.flexible(minimum: 0), spacing: 10),
                    ], spacing: 12) {
                        ForEach(items) { work in
                            WorkCardView(
                                workspace: workspace,
                                work: work,
                                open: { workspace.router.showWork(work.id, seed: feedSeed(anchor: work.id)) },
                                immerse: { workspace.router.showFeed(feedSeed(anchor: work.id)) }
                            )
                        }
                    }

                    if nextCursor != nil {
                        HStack {
                            Spacer()
                            if loadingMore {
                                ProgressView().controlSize(.small)
                            } else {
                                Button("加载更多") { Task { await loadMore() } }
                                    .buttonStyle(.bordered)
                            }
                            Spacer()
                        }
                        .padding(.vertical, 8)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
        }
        .background(VaultColors.vaultCanvas.ignoresSafeArea())
        .navigationTitle("搜索")
        .navigationBarTitleDisplayMode(.large)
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
                issue = nil
                return
            }
            await runSearch()
        }
    }

    private var quickBrowseSection: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 10) {
                Text("按类型浏览")
                    .font(.headline)
                LazyVGrid(columns: [
                    GridItem(.flexible(), spacing: 10),
                    GridItem(.flexible(), spacing: 10),
                ], spacing: 10) {
                    quickTypeTile(.video, title: "视频", icon: "film", color: VaultColors.chartVideo)
                    quickTypeTile(.imageAlbum, title: "图文", icon: "photo.on.rectangle", color: VaultColors.chartImage)
                    quickTypeTile(.liveAlbum, title: "实况", icon: "livephoto", color: VaultColors.chartLive)
                    Button {
                        workspace.router.openLibrary(availability: .unavailable)
                    } label: {
                        HStack(spacing: 10) {
                            Image(systemName: "shield.checkered")
                                .font(.title3)
                                .foregroundStyle(VaultColors.preservedDot)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("已失效留存").font(.subheadline.weight(.semibold))
                                Text("\(workspace.stats?.unavailableWorks.formatted() ?? "0") 条")
                                    .vaultNumber(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer(minLength: 0)
                        }
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .vaultCard(radius: 14)
                    }
                    .buttonStyle(.plain)
                }
            }

            if !workspace.collections.isEmpty {
                let topCollections = workspace.collections
                    .sorted { lhs, rhs in
                        if lhs.archivedWorks != rhs.archivedWorks {
                            return lhs.archivedWorks > rhs.archivedWorks
                        }
                        return lhs.name < rhs.name
                    }
                    .prefix(5)
                VStack(alignment: .leading, spacing: 10) {
                    Text("常用收藏夹")
                        .font(.headline)
                    ForEach(Array(topCollections)) { collection in
                        Button {
                            workspace.router.openCollection(collection.id)
                        } label: {
                            HStack(spacing: 12) {
                                Image(systemName: "folder.fill")
                                    .foregroundStyle(VaultColors.accent)
                                Text(collection.name)
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(VaultColors.textPrimary)
                                    .lineLimit(1)
                                Spacer(minLength: 0)
                                Text("\(collection.archivedWorks.formatted()) 条")
                                    .vaultNumber(.caption)
                                    .foregroundStyle(.secondary)
                                Image(systemName: "chevron.right")
                                    .font(.caption2)
                                    .foregroundStyle(.tertiary)
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 12)
                            .vaultCard(radius: 12)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    private func typeTitle(_ type: WorkType) -> String {
        switch type {
        case .video: "视频"
        case .imageAlbum: "图文"
        case .liveAlbum: "实况"
        default: "作品"
        }
    }

    private func quickTypeTile(_ type: WorkType, title: String, icon: String, color: Color) -> some View {
        Button {
            selectedType = type
        } label: {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.title3)
                    .foregroundStyle(color)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.subheadline.weight(.semibold))
                    if let count = workspace.stats?.byWorkType[type.rawValue] {
                        Text("\(count.formatted()) 条")
                            .vaultNumber(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vaultCard(radius: 14)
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
        } catch {
            if !Task.isCancelled, searchGeneration == token {
                issue = vaultErrorMessage(error)
            }
        }
    }

    private func loadMore() async {
        guard !loadingMore, let cursor = nextCursor else { return }
        let token = searchGeneration
        loadingMore = true
        defer { loadingMore = false }
        do {
            let query = try activeFilter.validatedQuery(pagination: .cursor(cursor), allAccountsCount: workspace.accounts.count)
            let result = try await workspace.session.api.works(query)
            guard !Task.isCancelled, searchGeneration == token else { return }
            var seen = Set(items.map(\.id))
            items.append(contentsOf: result.items.filter { seen.insert($0.id).inserted })
            total = result.total
            nextCursor = result.nextCursor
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

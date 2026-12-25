#if os(iOS)
import DyVaultCore
import SwiftUI

struct RootFeedTabView: View {
    let workspace: VaultWorkspace
    let isActive: Bool
    var reshuffleRequest = 0
    @Binding var clearScreen: Bool
    let onOpenCreator: (RecordID) -> Void
    let onOpenAuthor: (AuthorRoute) -> Void

    @AppStorage(ImmersivePreferences.rootFeedOrderKey) private var orderRaw = RootFeedOrder.random.rawValue
    @State private var source: RootFeedSource = .all
    @State private var seeds: [String: FeedSeed] = [:]
    @State private var randomSeeds: [String: Int64] = [:]
    @State private var avoidAnchorWorkID: RecordID?
    @State private var staleKeys: Set<String> = []
    @State private var loading = false
    @State private var emptyMessage: String?
    @State private var issue: String?
    @State private var refreshRevision = 0

    private var order: RootFeedOrder { RootFeedOrder(rawValue: orderRaw) ?? .random }
    private var accountID: RecordID? { workspace.session.selectedAccountID }
    private var cacheKey: String { "\(accountID.map(String.init) ?? "all")-\(source.rawValue)-\(order.rawValue)" }

    private func makeFilter(seed: Int64?) -> WorksFilter {
        var filter = WorksFilter()
        filter.accountID = accountID
        filter.source = source.workSource
        filter.sort = order.workSort
        filter.randomSeed = order == .random ? seed : nil
        filter.pageSize = 24
        return filter
    }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let seed = seeds[cacheKey], !seed.initialItems.isEmpty {
                ImmersiveFeedView(
                    workspace: workspace,
                    seed: seed,
                    isRootTab: true,
                    rootSource: $source,
                    rootOrder: order,
                    onToggleRootOrder: toggleOrder,
                    onReshuffleRootFeed: reshuffleCurrentFeed,
                    isActive: isActive,
                    externalClearScreen: $clearScreen,
                    hasStaleUpdate: staleKeys.contains(cacheKey),
                    onRefreshRootFeed: {
                        staleKeys.remove(cacheKey)
                        seeds[cacheKey] = nil
                        if order == .random {
                            randomSeeds[cacheKey] = WorksFilter.generateRandomSeed(excluding: randomSeeds[cacheKey])
                        }
                        refreshRevision += 1
                    },
                    onSaveSeed: { updated in
                        seeds[cacheKey] = updated
                    },
                    onOpenCreator: onOpenCreator,
                    onOpenAuthor: onOpenAuthor
                )
                .id("\(cacheKey)-\(refreshRevision)")
            } else if loading {
                VStack(spacing: 12) {
                    ProgressView()
                        .tint(.white)
                    Text("正在准备首页…")
                        .font(.footnote)
                        .foregroundStyle(VaultColors.textSecondary)
                }
            } else if let issue {
                emptyOverlay(
                    title: "暂时无法加载作品",
                    icon: "exclamationmark.triangle",
                    description: issue,
                    buttonTitle: "重试"
                ) {
                    refreshRevision += 1
                }
            } else {
                emptyOverlay(
                    title: emptyTitle,
                    icon: "play.rectangle.on.rectangle",
                    description: emptyMessage ?? "同步或归档作品后即可在这里沉浸浏览。",
                    buttonTitle: workspace.accounts.isEmpty ? "添加账号" : "刷新"
                ) {
                    if workspace.accounts.isEmpty {
                        workspace.router.openSettings(.newAccount)
                    } else {
                        refreshRevision += 1
                    }
                }
            }
        }
        .environment(\.colorScheme, .dark)
        .toolbar(.hidden, for: .navigationBar)
        .task(id: "\(cacheKey)-\(refreshRevision)-\(workspace.session.authEpoch)") {
            await loadSeed()
        }
        .onChange(of: reshuffleRequest) {
            reshuffleCurrentFeed()
        }
        .onChange(of: workspace.session.authEpoch) {
            seeds.removeAll()
            randomSeeds.removeAll()
            staleKeys.removeAll()
            avoidAnchorWorkID = nil
            refreshRevision += 1
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            for await topics in updates {
                guard !Task.isCancelled else { return }
                if !topics.isDisjoint(with: [.resync, .library]) {
                    if seeds[cacheKey] == nil {
                        refreshRevision += 1
                    } else {
                        staleKeys.formUnion(seeds.keys)
                    }
                }
            }
        }
    }

    private func reshuffleCurrentFeed() {
        let key = cacheKey
        avoidAnchorWorkID = seeds[key]?.anchorWorkID
        seeds[key] = nil
        staleKeys.remove(key)
        if order == .random {
            randomSeeds[key] = WorksFilter.generateRandomSeed(excluding: randomSeeds[key])
        }
        refreshRevision += 1
    }

    private func toggleOrder() {
        let next: RootFeedOrder = order == .random ? .latest : .random
        let nextKey = "\(accountID.map(String.init) ?? "all")-\(source.rawValue)-\(next.rawValue)"
        if next == .random && randomSeeds[nextKey] == nil {
            randomSeeds[nextKey] = WorksFilter.generateRandomSeed()
        }
        orderRaw = next.rawValue
    }

    private var emptyTitle: String {
        switch source {
        case .all: "还没有归档作品"
        case .like: "还没有喜欢作品"
        case .bookmark: "还没有收藏作品"
        }
    }

    private func emptyOverlay(
        title: String,
        icon: String,
        description: String,
        buttonTitle: String,
        action: @escaping () -> Void
    ) -> some View {
        VStack(spacing: 0) {
            ZStack {
                HStack(spacing: 22) {
                    ForEach(RootFeedSource.allCases) { item in
                        let selected = source == item
                        Button {
                            source = item
                        } label: {
                            VStack(spacing: 4) {
                                Text(item.rawValue)
                                    .font(.system(size: 16, weight: selected ? .semibold : .regular))
                                    .foregroundStyle(selected ? .white : .white.opacity(0.56))
                                Capsule()
                                    .fill(selected ? Color.white : Color.clear)
                                    .frame(width: 22, height: 2)
                            }
                            .frame(minHeight: 36)
                        }
                        .buttonStyle(.plain)
                    }
                }

                HStack {
                    if order == .random {
                        Button(action: reshuffleCurrentFeed) {
                            Image(systemName: "arrow.clockwise")
                                .font(.system(size: 16, weight: .medium))
                                .foregroundStyle(.white.opacity(0.76))
                                .frame(width: 40, height: 36)
                                .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("换一批随机")
                    }
                    Spacer()
                    Button(action: toggleOrder) {
                        HStack(spacing: 4) {
                            Image(systemName: order.icon)
                                .font(.system(size: 13, weight: .semibold))
                            Text(order.title)
                                .font(.system(size: 13, weight: order == .random ? .semibold : .medium))
                        }
                        .foregroundStyle(order == .random ? .white : .white.opacity(0.76))
                        .frame(minHeight: 36)
                        .padding(.horizontal, 4)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(order == .random ? "当前随机推荐，点击切换为最新" : "当前最近发现，点击切换为随机")
                }
            }
            .padding(.horizontal, 12)
            .padding(.top, 10)

            Spacer()

            VStack(spacing: 14) {
                Image(systemName: icon)
                    .font(.system(size: 36, weight: .light))
                    .foregroundStyle(VaultColors.textTertiary)
                Text(title)
                    .font(.headline)
                    .foregroundStyle(VaultColors.textPrimary)
                Text(description)
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 36)
                Button(action: action) {
                    Text(buttonTitle)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .padding(.horizontal, 22)
                        .frame(height: 38)
                        .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VaultColors.borderDefault, lineWidth: 0.5)
                        )
                }
                .buttonStyle(.plain)
                .padding(.top, 4)
            }

            Spacer()
        }
    }

    private func loadSeed() async {
        let key = cacheKey
        if let existing = seeds[key], !existing.initialItems.isEmpty, !staleKeys.contains(key) {
            return
        }
        if seeds[key] != nil {
            return
        }
        loading = true
        issue = nil
        emptyMessage = nil
        defer { loading = false }
        do {
            var usedSeed: Int64?
            if order == .random {
                let candidate = randomSeeds[key] ?? WorksFilter.generateRandomSeed()
                randomSeeds[key] = candidate
                usedSeed = candidate
            }
            var filter = makeFilter(seed: usedSeed)
            var query = try filter.validatedQuery(allAccountsCount: workspace.accounts.count)
            var page = try await workspace.session.api.works(query)
            guard !Task.isCancelled else { return }
            if order == .random, let avoidID = avoidAnchorWorkID, page.total > 1, page.items.first?.id == avoidID {
                let retrySeed = WorksFilter.generateRandomSeed(excluding: usedSeed)
                randomSeeds[key] = retrySeed
                usedSeed = retrySeed
                filter = makeFilter(seed: retrySeed)
                query = try filter.validatedQuery(allAccountsCount: workspace.accounts.count)
                page = try await workspace.session.api.works(query)
                guard !Task.isCancelled else { return }
            }
            avoidAnchorWorkID = nil
            guard let first = page.items.first else {
                seeds[key] = nil
                emptyMessage = source == .all ? "同步账号或归档作品后即可在这里浏览。" : "当前分类下暂无归档作品。"
                return
            }
            seeds[key] = FeedSeed(
                filter: filter,
                initialItems: page.items,
                anchorWorkID: first.id,
                nextCursor: page.nextCursor,
                totalCount: page.total,
                allAccountsCount: workspace.accounts.count
            )
            staleKeys.remove(key)
        } catch {
            if !Task.isCancelled {
                issue = vaultErrorMessage(error)
            }
        }
    }
}
#endif

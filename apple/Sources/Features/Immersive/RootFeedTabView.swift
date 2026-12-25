#if os(iOS)
import DyVaultCore
import SwiftUI

struct RootFeedTabView: View {
    let workspace: VaultWorkspace
    let isActive: Bool
    @Binding var clearScreen: Bool
    let onOpenCreator: (RecordID) -> Void
    let onOpenAuthor: (AuthorRoute) -> Void

    @State private var source: RootFeedSource = .all
    @State private var seeds: [String: FeedSeed] = [:]
    @State private var staleKeys: Set<String> = []
    @State private var loading = false
    @State private var emptyMessage: String?
    @State private var issue: String?
    @State private var refreshRevision = 0

    private var accountID: RecordID? { workspace.session.selectedAccountID }
    private var cacheKey: String { "\(accountID.map(String.init) ?? "all")-\(source.rawValue)" }

    private var activeFilter: WorksFilter {
        var filter = WorksFilter()
        filter.accountID = accountID
        filter.source = source.workSource
        filter.sort = .firstSeenDesc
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
                    isActive: isActive,
                    externalClearScreen: $clearScreen,
                    hasStaleUpdate: staleKeys.contains(cacheKey),
                    onRefreshRootFeed: {
                        staleKeys.remove(cacheKey)
                        seeds[cacheKey] = nil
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
                    Text("正在准备刷库…")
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
        .onChange(of: workspace.session.authEpoch) {
            seeds.removeAll()
            staleKeys.removeAll()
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
            let query = try activeFilter.validatedQuery(allAccountsCount: workspace.accounts.count)
            let page = try await workspace.session.api.works(query)
            guard !Task.isCancelled else { return }
            guard let first = page.items.first else {
                seeds[key] = nil
                emptyMessage = source == .all ? "同步账号或归档作品后即可在这里浏览。" : "当前分类下暂无归档作品。"
                return
            }
            seeds[key] = FeedSeed(
                filter: activeFilter,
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

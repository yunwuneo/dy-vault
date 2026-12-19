import DyVaultCore
import SwiftUI

struct CollectionDetailView: View {
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    let workspace: VaultWorkspace
    let collectionID: RecordID
    @State private var detail: CollectionView?
    @State private var issue: String?

    private var collection: CollectionView? {
        detail ?? workspace.collections.first { $0.id == collectionID }
    }

    var body: some View {
        #if os(iOS)
        let showBackLink = horizontalSizeClass != .compact
        #else
        let showBackLink = true
        #endif
        LibraryView(workspace: workspace, destination: .collection(collectionID),
                    collectionHeader: .init(workspace: workspace, collection: collection, issue: issue,
                                            showBackLink: showBackLink, refresh: reload))
            .task { await reload() }
            .task {
                let changes = await workspace.session.invalidations.updates()
                for await topics in changes where topics.contains(.collections) || topics.contains(.resync) {
                    await reload()
                }
            }
    }

    private func reload() async {
        do {
            let value = try await workspace.session.api.collection(collectionID)
            guard !Task.isCancelled else { return }
            detail = value
            issue = nil
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
    }
}

@MainActor
struct CollectionLibraryHeader {
    let workspace: VaultWorkspace
    let collection: CollectionView?
    let issue: String?
    let showBackLink: Bool
    let refresh: () async -> Void

    func content(total: Int64, feedButton: some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if showBackLink {
                Button("收藏夹", systemImage: "chevron.left") { workspace.router.navigate(.collections) }
                    .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
            }
            ViewThatFits(in: .horizontal) {
                HStack { title(total); Spacer(); actions(feedButton) }.fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 10) { title(total); actions(feedButton) }
            }
            if let collection {
                VStack(alignment: .leading, spacing: 8) {
                    if let description = collection.description, !description.isEmpty { Text(description).font(.subheadline) }
                    CollectionCoverage(collection: collection)
                    if collection.unavailableWorks > 0 {
                        Label("\(collection.unavailableWorks.formatted()) 条失效作品已留存", systemImage: "shield.checkered")
                            .vaultNumber(.caption).foregroundStyle(VaultColors.preservedText)
                    }
                }.padding(12).vaultCard()
            }
            if let issue {
                VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                    Button("重试") { Task { await refresh() } }
                }
            }
        }
    }

    private func title(_ total: Int64) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(collection?.name ?? "收藏夹作品").font(.title2.bold())
            Text("\(total.formatted()) 条作品").vaultNumber(.subheadline).foregroundStyle(.secondary)
            if let collection {
                CollectionAccountBadge(workspace: workspace, collection: collection)
                if collection.isRemoved {
                    StatusBadge(.init("源夹已移除 · 只读", .neutral, "archivebox"))
                }
                if collection.accountArchivedAt != nil {
                    StatusBadge(.init("账号已归档 · 只读", .neutral, "archivebox"))
                }
            }
        }
    }

    private func actions(_ feedButton: some View) -> some View {
        HStack {
            feedButton
            if let collection { CollectionSyncMenu(workspace: workspace, collection: collection) }
        }
    }
}

struct CollectionSyncMenu: View {
    let workspace: VaultWorkspace
    var collection: CollectionView?
    var iconOnly = false

    private var accounts: [AccountView] {
        if let collection { return workspace.account(collection.accountID).map { [$0] } ?? [] }
        if let account = workspace.selectedAccount { return [account] }
        return workspace.accounts
    }

    private var disabledReason: String? {
        if collection?.isRemoved == true { return "源夹已移除 · 只读" }
        if collection?.accountArchivedAt != nil || workspace.selectedAccount?.isArchived == true && collection == nil {
            return "账号已归档 · 只读"
        }
        if !accounts.contains(where: workspace.canSync) { return "没有可同步的账号，或同步正在运行" }
        return nil
    }

    var body: some View {
        Menu {
            if collection != nil || accounts.count == 1 {
                if let account = accounts.first { options([account]) }
            } else {
                Menu("所有可用账号") { options(accounts.filter(workspace.canSync)) }
                ForEach(accounts) { account in
                    Menu(account.displayName) { options([account]) }
                        .disabled(!workspace.canSync(account))
                }
            }
        } label: {
            if iconOnly {
                Image(systemName: "arrow.trianglehead.2.clockwise")
                    .accessibilityLabel(collection == nil ? "同步全部收藏夹" : "同步此夹")
            } else {
                Label(collection == nil ? "同步全部收藏夹" : "同步此夹", systemImage: "arrow.trianglehead.2.clockwise")
            }
        }.disabled(workspace.mutationPending || disabledReason != nil)
            .accessibilityHint(disabledReason ?? "")
            .help(disabledReason ?? "同步收藏夹")
    }

    @ViewBuilder private func options(_ targets: [AccountView]) -> some View {
        Button("增量同步") { submit(targets, mode: .incremental) }
        Button("深度对账") { submit(targets, mode: .deep) }
    }

    private func submit(_ targets: [AccountView], mode: SyncJobMode) {
        guard disabledReason == nil else { return }
        workspace.syncCollections(targets, collectionID: collection?.id, mode: mode)
    }
}

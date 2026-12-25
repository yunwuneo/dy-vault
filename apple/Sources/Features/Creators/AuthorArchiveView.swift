import DyVaultCore
import SwiftUI

struct AuthorArchiveView: View {
    @Environment(\.openURL) private var openURL
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    let author: AuthorRoute
    var zoomNamespace: Namespace.ID? = nil
    var activeWorkID: Binding<RecordID?>? = nil
    var onOpenFeed: ((PushedFeedRoute) -> Void)? = nil
    var onSubscribedCreator: ((RecordID) -> Void)? = nil

    @State private var enrichedUniqueID: String?
    @State private var enrichedSignature: String?
    @State private var signatureExpanded = false
    @State private var signatureTruncated = false
    @State private var selectedTab: AuthorTab = .works
    @State private var unavailableTotal: Int64 = 0
    @State private var items: [WorkSummary] = []
    @State private var nextCursor: String?
    @State private var usedCursors: Set<String> = []
    @State private var total: Int64 = 0
    @State private var loading = true
    @State private var loadingMore = false
    @State private var issue: String?
    @State private var moreIssue: String?
    @State private var subscribing = false
    @State private var nearBottom = false
    @State private var generation = UUID()
    @Namespace private var localZoomNS
    @Namespace private var tabIndicatorNS

    private var zoomPrefix: String { "author-\(author.secUID)" }

    private enum AuthorTab: String, CaseIterable, Identifiable {
        case works = "作品"
        case unavailable = "已失效"
        var id: Self { self }
    }

    private var availableTabs: [AuthorTab] {
        unavailableTotal > 0 ? [.works, .unavailable] : [.works]
    }

    private var resolvedUniqueID: String? {
        author.uniqueID ?? enrichedUniqueID
    }

    private var resolvedSignature: String? {
        author.signature ?? enrichedSignature
    }

    private var availableAccounts: [AccountView] {
        workspace.accounts.filter { !$0.isArchived && $0.authStatus == .active }
    }

    private var preferredSubscribeAccount: AccountView? {
        if let selected = workspace.selectedAccount, !selected.isArchived, selected.authStatus == .active {
            return selected
        }
        return availableAccounts.count == 1 ? availableAccounts.first : nil
    }

    private var filter: WorksFilter {
        var value = WorksFilter()
        value.accountID = workspace.session.selectedAccountID
        value.authorSecUID = author.secUID
        value.availability = selectedTab == .unavailable ? .unavailable : .all
        value.sort = selectedTab == .unavailable ? .disappearedDesc : .publishedDesc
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
                    header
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
            .navigationTitle("")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .onScrollGeometryChange(for: Bool.self) { geo in
                geo.contentSize.height - geo.visibleRect.maxY <= 520
            } action: { _, close in
                nearBottom = close
            }
            .task(id: nearBottom && moreIssue == nil ? nextCursor : nil) {
                if nearBottom && moreIssue == nil { await loadMore() }
            }
            .refreshable {
                await loadWorks()
            }
            .task(id: author.secUID) {
                await enrichAuthorMetadata()
                await fetchUnavailableCount()
            }
            .task(id: filter) {
                await loadWorks()
            }
            .onChange(of: activeWorkID?.wrappedValue) { _, newID in
                guard let newID, items.contains(where: { $0.id == newID }) else { return }
                withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                    reader.scrollTo(newID, anchor: .center)
                }
            }
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 14) {
            // Layer 1: 64pt avatar + 20pt bold nickname + @uniqueID / ipLabel
            HStack(spacing: 14) {
                CreatorAvatarView(
                    session: workspace.session,
                    source: .archived(path: author.avatarURL),
                    nickname: author.nickname,
                    size: 64
                )

                VStack(alignment: .leading, spacing: 4) {
                    Text(author.nickname)
                        .font(.system(size: 20, weight: .bold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .lineLimit(1)
                    let meta = [resolvedUniqueID.map { "@\($0)" }, author.ipLabel].compactMap { $0 }.joined(separator: " · ")
                    Text(meta.isEmpty ? "未订阅作者" : meta)
                        .font(.system(size: 13))
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }

            // Layer 2: max 2 lines signature (tap to expand/collapse)
            if let signature = resolvedSignature, !signature.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text(signature)
                        .font(.subheadline)
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(signatureExpanded ? nil : 2)
                        .background {
                            GeometryReader { visibleProxy in
                                Text(signature)
                                    .font(.subheadline)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(width: visibleProxy.size.width, alignment: .leading)
                                    .hidden()
                                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { fullHeight in
                                        signatureTruncated = fullHeight > visibleProxy.size.height + 2
                                    }
                            }
                        }
                    if signatureExpanded || signatureTruncated {
                        Text(signatureExpanded ? "收起" : "展开")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(VaultColors.textPrimary)
                    }
                }
                .contentShape(.rect)
                .onTapGesture {
                    if signatureExpanded || signatureTruncated {
                        signatureExpanded.toggle()
                    }
                }
            }

            // Layer 3: tabular-nums metric + 1 primary Subscribe + 1 secondary menu
            HStack(spacing: 20) {
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Text(total.formatted())
                        .vaultNumber(.system(size: 17, weight: .bold))
                        .foregroundStyle(VaultColors.textPrimary)
                    Text("已归档")
                        .font(.system(size: 12))
                        .foregroundStyle(VaultColors.textSecondary)
                }
                if unavailableTotal > 0 {
                    HStack(alignment: .firstTextBaseline, spacing: 4) {
                        Text(unavailableTotal.formatted())
                            .vaultNumber(.system(size: 17, weight: .bold))
                            .foregroundStyle(VaultColors.textPrimary)
                        Text("已留存")
                            .font(.system(size: 12))
                            .foregroundStyle(VaultColors.textSecondary)
                    }
                }
                Spacer(minLength: 0)
            }

            HStack(spacing: 10) {
                subscribeControl

                Menu {
                    Button("复制 sec_uid", systemImage: "document.on.document") {
                        copyWorkText(author.secUID)
                        workspace.router.notify("已复制 sec_uid")
                    }
                    if let url = trustedProfileURL(author.secUID) {
                        Button("在抖音打开主页", systemImage: "arrow.up.right.square") { openURL(url) }
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .frame(width: 38, height: 38)
                        .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .strokeBorder(VaultColors.borderDefault, lineWidth: 1)
                        )
                }
                .accessibilityLabel("更多作者操作")
            }
        }
    }

    @ViewBuilder private var subscribeControl: some View {
        if let account = preferredSubscribeAccount {
            Button {
                subscribeAuthor(account: account)
            } label: {
                subscribeButtonLabel
            }
            .buttonStyle(.plain)
            .disabled(subscribing || workspace.writePause != nil)
        } else if availableAccounts.count > 1 {
            Menu {
                ForEach(availableAccounts) { account in
                    Button("订阅到 \(account.displayName)") {
                        subscribeAuthor(account: account)
                    }
                }
            } label: {
                subscribeButtonLabel
            }
            .disabled(subscribing || workspace.writePause != nil)
        } else {
            Button {
                workspace.router.openSettings(.newAccount)
            } label: {
                subscribeButtonLabel
            }
            .buttonStyle(.plain)
        }
    }

    private var subscribeButtonLabel: some View {
        HStack(spacing: 6) {
            if subscribing {
                ProgressView().controlSize(.small).tint(VaultColors.ctaForeground)
            }
            Text(subscribing ? "正在订阅…" : "订阅博主")
        }
        .font(.subheadline.weight(.semibold))
        .foregroundStyle(VaultColors.ctaForeground)
        .frame(maxWidth: .infinity)
        .frame(height: 38)
        .background(VaultColors.ctaFill, in: .rect(cornerRadius: 10, style: .continuous))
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
                                    .matchedGeometryEffect(id: "authorTabUnderline", in: tabIndicatorNS)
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
                Text("\(total.formatted()) 条")
                    .vaultNumber(.caption)
                    .foregroundStyle(VaultColors.textSecondary)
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
                        onOpenDetail: { workspace.router.showWork(work.id, seed: feedSeed(anchor: work.id)) }
                    )
                    .id(work.id)
                    #if os(iOS)
                    if let zoomNamespace {
                        tile.matchedTransitionSource(id: "\(zoomPrefix)-\(work.id)", in: zoomNamespace)
                    } else {
                        tile.matchedTransitionSource(id: "\(zoomPrefix)-\(work.id)", in: localZoomNS)
                    }
                    #else
                    tile
                    #endif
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

    private func enrichAuthorMetadata() async {
        guard author.signature == nil || author.uniqueID == nil else { return }
        do {
            let page = try await workspace.session.api.authors(
                q: author.secUID,
                accountID: workspace.session.selectedAccountID,
                pageSize: 10
            )
            if let match = page.items.first(where: { $0.secUID == author.secUID }) {
                if enrichedUniqueID == nil { enrichedUniqueID = match.uniqueID }
                if enrichedSignature == nil { enrichedSignature = match.signature }
            }
        } catch {
            // Optional metadata enrichment.
        }
    }

    private func fetchUnavailableCount() async {
        do {
            var qFilter = WorksFilter()
            qFilter.accountID = workspace.session.selectedAccountID
            qFilter.authorSecUID = author.secUID
            qFilter.availability = .unavailable
            qFilter.pageSize = 1
            let query = try qFilter.validatedQuery(allAccountsCount: workspace.accounts.count)
            let page = try await workspace.session.api.works(query)
            guard !Task.isCancelled else { return }
            unavailableTotal = page.total
        } catch {
            // Ignore optional count fetch error.
        }
    }

    private func subscribeAuthor(account: AccountView) {
        guard !subscribing else { return }
        subscribing = true
        Task {
            defer { subscribing = false }
            do {
                let result = try await workspace.session.api.createCreator(
                    .online(accountID: account.id, inputText: author.secUID, syncEnabled: true, syncNow: true)
                )
                await workspace.invalidateCreators([result.creator.id])
                workspace.router.notify("已订阅 \(result.creator.displayName)")
                if let onSubscribedCreator {
                    onSubscribedCreator(result.creator.id)
                } else {
                    workspace.router.openCreator(result.creator.id)
                }
            } catch {
                workspace.router.notify(vaultErrorMessage(error), tone: .danger)
            }
        }
    }

    private func trustedProfileURL(_ secUID: String) -> URL? {
        guard secUID.range(of: #"\A[A-Za-z0-9_-]{1,256}\z"#, options: .regularExpression) != nil,
              !["self", "detail", "profile"].contains(secUID.lowercased()) else { return nil }
        return URL(string: "https://www.douyin.com/user/\(secUID)")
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
                contextTitle: author.nickname,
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

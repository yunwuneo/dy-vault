import DyVaultCore
import SwiftUI
#if os(macOS)
import AppKit
#endif

struct RootShellView: View {
    let app: VaultAppState
    let router: VaultRouter
    let ready: Bool
    let startupError: String?
    let retryStartup: () -> Void

    var body: some View {
        Group {
            if let startupError {
                VaultEmptyState(title: "无法打开服务器配置", icon: "server.rack", description: startupError) {
                    Button("重试", action: retryStartup).buttonStyle(.borderedProminent)
                }
            } else if !ready {
                ProgressView("正在打开档案库…")
            } else if let session = app.session {
                SessionShell(app: app, workspace: VaultWorkspace(session: session, router: router))
                    .id(session.sessionInstanceID)
            } else {
                OnboardingConnectView(app: app, canManageServers: !app.registry.profiles.isEmpty,
                                      onManageServers: { router.sheet = .servers })
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(VaultColors.vaultCanvas.ignoresSafeArea())
        .onChange(of: serverIdentity) { old, new in
            if old != new { router.reset() }
        }
        .sheet(isPresented: Binding(
            get: { router.sheet == .servers },
            set: { if !$0 && router.sheet == .servers { router.sheet = nil; router.passwordLoginRequested = false } }
        )) {
            ServerManagerSheet(app: app, router: router)
        }
        .alert("中断上传？", isPresented: Binding(
            get: { router.pendingNavigation != nil },
            set: { if !$0 { router.pendingNavigation = nil } }
        )) {
            Button("中断上传", role: .destructive) { router.confirmLeavingImport() }
            Button("继续上传", role: .cancel) {}
        } message: {
            Text(router.uploadWarning)
        }
    }

    private var serverIdentity: ServerIdentity? {
        app.session.map { .init(id: $0.profile.id, url: $0.profile.baseURL) }
    }

    private struct ServerIdentity: Equatable {
        let id: UUID
        let url: URL
    }
}

private struct SessionShell: View {
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var workspace: VaultWorkspace
    @State private var probing = true
    @State private var probeError: String?
    @State private var hasConnected = false
    @State private var accountPickerPresented = false
    @State private var searchPresented = false
    @State private var recoveryManagerPresented = false
    @State private var logoutPresented = false
    #if os(iOS)
    @State private var activePhoneTab: PhoneTab = .feed
    @State private var feedPath: [PhoneStackRoute] = []
    @State private var creatorPath: [PhoneStackRoute] = []
    @State private var profilePath: [PhoneStackRoute] = []
    @State private var searchPath: [PhoneStackRoute] = []
    @State private var phoneSearchText = ""
    @State private var feedClearScreen = false
    @State private var feedReshuffleRequest = 0
    @State private var activeWorkIDByFeed: [UUID: RecordID] = [:]
    @State private var feedTabActiveWorkID: RecordID?
    @State private var profileActiveWorkID: RecordID?
    @State private var creatorActiveWorkID: RecordID?
    @State private var searchActiveWorkID: RecordID?
    @State private var incomingProfileTab: ProfileVaultTab?
    @State private var incomingProfileFilter: WorksFilter?
    @Namespace private var feedZoomNS
    @Namespace private var profileZoomNS
    @Namespace private var creatorZoomNS
    @Namespace private var searchZoomNS
    #endif
    @State private var lastToastByKey: [String: Date] = [:]
    let app: VaultAppState

    init(app: VaultAppState, workspace: VaultWorkspace) {
        self.app = app
        _workspace = State(initialValue: workspace)
    }

    private var router: VaultRouter { workspace.router }
    private var session: VaultSession { workspace.session }
    private var serverName: String {
        app.registry.profiles.first { $0.id == session.profile.id }?.name ?? session.profile.name
    }
    private var authorized: Bool {
        workspace.authorized
    }
    private var presentsWork: Bool {
        authorized && (router.workPresentation != nil || router.sheet == .workDetail || router.sheet == .immersive)
    }
    private var usesWorkOverlay: Bool {
        #if os(macOS)
        true
        #else
        reduceMotion
        #endif
    }

    private var compact: Bool {
        #if os(iOS)
        horizontalSizeClass == .compact
        #else
        false
        #endif
    }

    var body: some View {
        Group {
            if hasConnected || authorized {
                shell
                    .opacity(authorized ? 1 : 0)
                    .allowsHitTesting(authorized)
                    .accessibilityHidden(!authorized)
            } else if probing {
                ProgressView("正在连接 \(serverName)…")
            } else {
                VStack(spacing: 0) {
                    if let probeError {
                        VaultNotice(status: .init(probeError, .warn, "exclamationmark.triangle")) {
                            Button("重新连接") { Task { await probe() } }
                        }.padding(.horizontal).padding(.top)
                    }
                    OnboardingConnectView(app: app, profile: session.profile, canManageServers: true,
                                          onManageServers: { router.sheet = .servers })
                }
            }
        }
        .task { await probe() }
        .onChange(of: authorized, initial: true) { _, connected in
            if connected {
                if hasConnected { Task { await session.invalidations.invalidateNow([.resync]) } }
                hasConnected = true
            }
            else if hasConnected {
                router.sheet = nil
                router.settingsRoute = nil
                accountPickerPresented = false
                searchPresented = false
            }
        }
        .sheet(isPresented: Binding(
            get: { hasConnected && !authorized && !probing },
            set: { _ in }
        )) {
            OnboardingConnectView(app: app, profile: session.profile, reauthenticating: true, canManageServers: true,
                                  onManageServers: { recoveryManagerPresented = true })
                .interactiveDismissDisabled()
                .sheet(isPresented: $recoveryManagerPresented) { ServerManagerSheet(app: app, router: router) }
                #if os(macOS)
                .frame(minWidth: 490, minHeight: 580)
                #endif
        }
        .alert(session.profile.authMethod == .apiKey ? "断开服务器连接？" : "退出登录？", isPresented: $logoutPresented) {
            Button(session.profile.authMethod == .apiKey ? "断开连接" : "退出登录", role: .destructive) {
                Task {
                    do {
                        if session.profile.authMethod == .apiKey {
                            try await app.select(nil)
                        } else {
                            hasConnected = false
                            defer {
                                session.selectedAccountID = nil
                                router.reset()
                            }
                            try await session.logout()
                        }
                    } catch {
                        if session.profile.authMethod == .sessionCookie { probeError = vaultErrorMessage(error) }
                        else { router.notify(vaultErrorMessage(error), tone: .danger) }
                    }
                }
            }
            Button("取消", role: .cancel) {}
        }
    }

    @ViewBuilder private var shell: some View {
        let scope = ShellScope(account: session.selectedAccountID, epoch: session.authEpoch, authorized: authorized)
        Group {
            #if os(iOS)
            if compact { phoneTabs } else { split }
            #else
            split
            #endif
        }
        .allowsHitTesting(!usesWorkOverlay || !presentsWork)
        .accessibilityHidden(usesWorkOverlay && presentsWork)
        .task(id: scope) {
            if authorized { await workspace.monitor(accountID: scope.account) }
        }
        .task(id: SessionScope(epoch: session.authEpoch, authorized: authorized)) {
            await workspace.monitorStorage()
        }
        .task(id: StoragePollScope(session: .init(epoch: session.authEpoch, authorized: authorized),
                                   account: session.selectedAccountID, active: workspace.storageOperationActive,
                                   foreground: session.isForeground, access: workspace.storageAccess)) {
            await workspace.pollStorageIfActive()
        }
        #if os(macOS)
        .background { VaultNavigationKeyHandler(workspace: workspace) }
        #endif
        .task(id: authorized) {
            if authorized { await listenForToasts() }
        }
        .onChange(of: router.refreshRequest) {
            Task { await session.invalidations.invalidateNow([.resync]) }
        }
        .onChange(of: router.searchRequest) { searchPresented = true }
        #if os(iOS)
        .onChange(of: router.navigationRequest) {
            guard compact else { return }
            if let replacement = router.creatorReplacement {
                router.clearCreatorReplacement()
                replaceCreator(from: replacement.from, to: replacement.to)
                return
            }
            handleCompactDestination(router.destination)
        }
        .onChange(of: router.jobRequest) {
            guard compact, router.destination == .jobs else { return }
            activePhoneTab = .profile
            let target: [PhoneStackRoute] = [.hub, .hubRoute(router.jobRoute == .events ? .events : .jobs)]
            if profilePath != target { profilePath = target }
        }
        .onChange(of: router.settingsRequest, initial: true) {
            guard compact, let route = router.settingsRoute else { return }
            activePhoneTab = .profile
            let target = PhoneStackRoute.hubRoute(.settings(route.section))
            if profilePath.last != target { profilePath = [.hub, target] }
            if route.section != .accounts && route.section != .storage { router.settingsRoute = nil }
        }
        #endif
        .overlay {
            if usesWorkOverlay, authorized, let presentation = router.workPresentation {
                workPresentationView(presentation).transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.18), value: usesWorkOverlay && presentsWork)
        #if os(macOS)
        .toolbarVisibility(presentsWork ? .hidden : .automatic, for: .windowToolbar)
        #endif
        .overlay(alignment: compact ? .top : .bottomTrailing) {
            if router.sheet == nil && router.workPresentation == nil && (router.settingsRoute == nil || router.settingsRoute?.section == .storage) {
                ToastOverlay(router: router)
            }
        }
        .sheet(item: presentedSheet, onDismiss: router.completeSheetDismissal) { sheet in
            sheetContent(sheet)
                .overlay(alignment: compact ? .top : .bottomTrailing) { ToastOverlay(router: router) }
        }
        #if os(iOS)
        .fullScreenCover(item: presentedWorkCover) { presentation in
            workPresentationView(presentation)
        }
        #endif
        #if os(macOS)
        .focusedSceneValue(\.vaultCommands, authorized ? VaultCommandContext(workspace: workspace, logout: requestLogout) : nil)
        #endif
    }

    #if os(iOS)
    private var presentedWorkCover: Binding<VaultWorkPresentation?> {
        Binding(
            get: { (!usesWorkOverlay && authorized) ? router.workPresentation : nil },
            set: { if $0 == nil { router.closeWorkPresentation() } }
        )
    }
    #endif

    private func workPresentationView(_ presentation: VaultWorkPresentation) -> some View {
        Group {
            switch presentation {
            case .workDetail(let id, let seed):
                WorkDetailView(workspace: workspace, workID: id, seed: seed).id(id)
            case .immersive(let seed):
                ImmersiveFeedView(workspace: workspace, seed: seed).id(seed.anchorWorkID)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black.ignoresSafeArea())
        .overlay(alignment: compact ? .top : .bottomTrailing) {
            if case .workDetail = presentation {
                ToastOverlay(router: router).padding(.top, compact ? 52 : 0)
            }
        }
    }

    private struct SessionScope: Hashable {
        let epoch: UInt64
        let authorized: Bool
    }

    private struct StoragePollScope: Equatable {
        let session: SessionScope
        let account: RecordID?
        let active: Bool
        let foreground: Bool
        let access: StorageAccessState
    }

    private struct ShellScope: Hashable {
        let account: RecordID?
        let epoch: UInt64
        let authorized: Bool
    }

    private var presentedSheet: Binding<VaultSheet?> {
        Binding(
            get: {
                guard authorized, let sheet = router.sheet, sheet != .servers else { return nil }
                guard sheet != .immersive, sheet != .workDetail else { return nil }
                return sheet
            },
            set: {
                guard let current = router.sheet, current != .servers, current != .immersive, current != .workDetail else { return }
                router.sheet = $0
            }
        )
    }

    private var split: some View {
        @Bindable var router = router
        return NavigationSplitView(columnVisibility: $router.sidebarVisibility) {
            List(selection: Binding<VaultDestination?>(
                get: {
                    if case .creator = router.destination { return .creators }
                    return router.destination
                },
                set: { if let destination = $0 { router.navigate(destination) } }
            )) {
                Section {
                    brand
                    if workspace.showAccountContext {
                        accountButton.popover(isPresented: $accountPickerPresented, arrowEdge: .leading) {
                            AccountSwitcherView(workspace: workspace) { accountPickerPresented = false }
                                .frame(width: 272)
                                .frame(maxHeight: 500)
                        }
                    }
                }
                Section {
                    ForEach(VaultDestination.primary) { destination in navRow(destination).tag(destination) }
                }
                if !workspace.collections.isEmpty {
                    Section("自定义收藏夹") {
                        ForEach(workspace.collections.prefix(5)) { collection in
                            HStack {
                                Label(collection.name, systemImage: collection.state == .removedFromSource ? "archivebox" : "folder")
                                    .lineLimit(1)
                                Spacer(minLength: 0)
                                if session.selectedAccountID == nil, workspace.showAccountContext,
                                   let account = workspace.account(collection.accountID) {
                                    VaultAccountBadge(account: account, iconOnly: true)
                                }
                            }.tag(VaultDestination.collection(collection.id))
                        }
                        if workspace.collections.count > 5 {
                            Button("查看全部", systemImage: "arrow.right") { router.navigate(.collections) }
                        }
                    }
                }
            }
            .listStyle(.sidebar)
            .safeAreaInset(edge: .bottom, spacing: 0) { sidebarFooter }
            .navigationSplitViewColumnWidth(min: 216, ideal: 240, max: 288)
            .background(reduceTransparency ? VaultColors.glassCanvasSolid : Color.clear)
        } detail: {
            mainPage(router.destination)
                .toolbar { toolbar(compact: false) }
                .modifier(VaultSearchModifier(text: $router.searchText, presented: $searchPresented,
                                              inlineChanges: isLibrary(router.destination), submit: router.applySearch))
        }
        .navigationSplitViewStyle(.balanced)
    }

    #if os(iOS)
    private enum PhoneTab: String, CaseIterable, Identifiable {
        case feed, creators, profile, search
        var id: Self { self }

        var title: String {
            switch self {
            case .feed: "首页"
            case .creators: "博主"
            case .profile: "我的"
            case .search: "搜索"
            }
        }

        var icon: String {
            switch self {
            case .feed: "house"
            case .creators: "person.crop.rectangle.stack"
            case .profile: "person"
            case .search: "magnifyingglass"
            }
        }
    }

    private enum PhoneStackRoute: Hashable {
        case feed(PushedFeedRoute)
        case author(AuthorRoute)
        case creator(RecordID)
        case collection(RecordID)
        case hub
        case hubRoute(PhoneHubRoute)
    }

    private func handleCompactDestination(_ destination: VaultDestination) {
        switch destination {
        case .library:
            let filter = router.libraryFilter
            if let author = filter.authorSecUID, !author.isEmpty {
                let route = PhoneStackRoute.author(.init(
                    secUID: author,
                    nickname: router.libraryAuthorName ?? "作者"
                ))
                pushOnCurrentTab(route)
            } else if let q = filter.q, !q.isEmpty {
                phoneSearchText = q
                activePhoneTab = .search
                searchPath.removeAll()
            } else {
                activePhoneTab = .profile
                profilePath.removeAll()
                switch filter.source {
                case .like: incomingProfileTab = .like
                case .bookmark: incomingProfileTab = .bookmark
                default: incomingProfileTab = filter.availability == .unavailable ? .unavailable : .all
                }
                if filter.archiveStatus != nil || filter.workType != nil || filter.codec != .all
                    || filter.source == .localImport || filter.source == .manualURL || filter.source == .creator
                    || filter.publishedFrom != nil || filter.publishedTo != nil
                    || !filter.includeRemovedRelations || filter.sort != WorksFilter().sort {
                    incomingProfileFilter = filter
                } else {
                    incomingProfileFilter = WorksFilter()
                }
            }
        case .collection(let id):
            pushOnCurrentTab(.collection(id))
        case .creator(let id):
            if activePhoneTab != .creators {
                pushOnCurrentTab(.creator(id))
            } else if creatorPath.last != .creator(id) {
                creatorPath = [.creator(id)]
            }
        case .creators:
            activePhoneTab = .creators
            creatorPath.removeAll()
        case .jobs:
            activePhoneTab = .profile
            let target: [PhoneStackRoute] = [.hub, .hubRoute(router.jobRoute == .events ? .events : .jobs)]
            if profilePath != target { profilePath = target }
        case .unavailable:
            activePhoneTab = .profile
            let target: [PhoneStackRoute] = [.hub, .hubRoute(.unavailable)]
            if profilePath != target { profilePath = target }
        case .imports:
            activePhoneTab = .profile
            let target: [PhoneStackRoute] = [.hub, .hubRoute(.imports)]
            if profilePath != target { profilePath = target }
        case .settings:
            break
        case .dashboard:
            activePhoneTab = .profile
            if profilePath.last != .hub { profilePath = [.hub] }
        case .collections:
            activePhoneTab = .profile
            profilePath.removeAll()
            incomingProfileTab = .bookmark
        }
    }

    private func replaceCreator(from sourceID: RecordID, to targetID: RecordID) {
        func replace(in path: inout [PhoneStackRoute]) -> Bool {
            if let idx = path.lastIndex(of: .creator(sourceID)) {
                path[idx] = .creator(targetID)
                return true
            }
            return false
        }
        switch activePhoneTab {
        case .feed:
            if !replace(in: &feedPath) { feedPath.append(.creator(targetID)) }
        case .creators:
            if !replace(in: &creatorPath) { creatorPath.append(.creator(targetID)) }
        case .profile:
            if !replace(in: &profilePath) { profilePath.append(.creator(targetID)) }
        case .search:
            if !replace(in: &searchPath) { searchPath.append(.creator(targetID)) }
        }
    }

    private func stackPathBinding(for tab: PhoneTab, storage: Binding<[PhoneStackRoute]>) -> Binding<[PhoneStackRoute]> {
        Binding(
            get: { storage.wrappedValue },
            set: { next in
                let old = storage.wrappedValue
                // Clean up feed zoom anchor entries for popped feed routes.
                let oldFeedIDs = Set(old.compactMap { if case .feed(let r) = $0 { return r.id } else { return nil } })
                let newFeedIDs = Set(next.compactMap { if case .feed(let r) = $0 { return r.id } else { return nil } })
                for removed in oldFeedIDs.subtracting(newFeedIDs) {
                    activeWorkIDByFeed.removeValue(forKey: removed)
                }

                let leavingImports = tab == .profile && old.last == .hubRoute(.imports) && !next.contains(.hubRoute(.imports))
                if leavingImports {
                    router.allowLeavingImport {
                        storage.wrappedValue = next
                        router.syncPoppedDestination(.dashboard)
                    }
                    return
                }
                storage.wrappedValue = next
                if let last = next.last {
                    switch last {
                    case .creator(let id):
                        router.syncPoppedDestination(.creator(id))
                    case .collection(let id):
                        router.syncPoppedDestination(.collection(id))
                    case .hubRoute(.jobs):
                        router.syncPoppedDestination(.jobs)
                    case .hubRoute(.events):
                        router.syncPoppedDestination(.jobs)
                    case .hubRoute(.unavailable):
                        router.syncPoppedDestination(.unavailable)
                    case .hubRoute(.imports):
                        router.syncPoppedDestination(.imports)
                    case .hubRoute(.settings(let section)):
                        if router.settingsRoute?.section != section { router.settingsRoute = nil }
                        router.syncPoppedDestination(.settings)
                    case .hub:
                        router.syncPoppedDestination(.dashboard)
                    default:
                        break
                    }
                } else {
                    switch tab {
                    case .creators: router.syncPoppedDestination(.creators)
                    case .profile: router.syncPoppedDestination(.library)
                    default: break
                    }
                }
            }
        )
    }

    @ViewBuilder private var phoneTabs: some View {
        let selection = Binding(
            get: { activePhoneTab },
            set: selectPhoneTab
        )
        let feedBinding = stackPathBinding(for: .feed, storage: $feedPath)
        let creatorBinding = stackPathBinding(for: .creators, storage: $creatorPath)
        let profileBinding = stackPathBinding(for: .profile, storage: $profilePath)
        let searchBinding = stackPathBinding(for: .search, storage: $searchPath)

        let tabs = TabView(selection: selection) {
            Tab(PhoneTab.feed.title, systemImage: PhoneTab.feed.icon, value: PhoneTab.feed) {
                NavigationStack(path: feedBinding) {
                    RootFeedTabView(
                        workspace: workspace,
                        isActive: activePhoneTab == .feed && feedPath.isEmpty && authorized && router.workPresentation == nil && router.sheet == nil,
                        reshuffleRequest: feedReshuffleRequest,
                        clearScreen: $feedClearScreen,
                        onOpenCreator: { id in feedPath.append(.creator(id)) },
                        onOpenAuthor: { author in feedPath.append(.author(author)) }
                    )
                    .toolbar(feedClearScreen && feedPath.isEmpty ? .hidden : .visible, for: .tabBar)
                    .navigationDestination(for: PhoneStackRoute.self) { route in
                        phoneStackDestination(route, tab: .feed, path: feedBinding, zoomNS: feedZoomNS, activeWorkID: $feedTabActiveWorkID)
                    }
                }
            }

            Tab(PhoneTab.creators.title, systemImage: PhoneTab.creators.icon, value: PhoneTab.creators) {
                NavigationStack(path: creatorBinding) {
                    mainPage(.creators)
                        .navigationDestination(for: PhoneStackRoute.self) { route in
                            phoneStackDestination(route, tab: .creators, path: creatorBinding, zoomNS: creatorZoomNS, activeWorkID: $creatorActiveWorkID)
                        }
                }
            }

            Tab(PhoneTab.profile.title, systemImage: PhoneTab.profile.icon, value: PhoneTab.profile) {
                NavigationStack(path: profileBinding) {
                    ProfileVaultView(
                        workspace: workspace,
                        serverName: serverName,
                        zoomNamespace: profileZoomNS,
                        onOpenHub: { profilePath.append(.hub) },
                        onOpenFeed: { route in pushFeed(route, onto: $profilePath) },
                        onOpenAuthor: { author in profilePath.append(.author(author)) },
                        onOpenCreator: { id in profilePath.append(.creator(id)) },
                        activeWorkID: $profileActiveWorkID,
                        incomingTab: $incomingProfileTab,
                        incomingFilter: $incomingProfileFilter
                    )
                    .navigationDestination(for: PhoneStackRoute.self) { route in
                        phoneStackDestination(route, tab: .profile, path: profileBinding, zoomNS: profileZoomNS, activeWorkID: $profileActiveWorkID)
                    }
                }
            }
            .badge(profileCriticalBadge.map { Text($0) })

            Tab(value: PhoneTab.search, role: .search) {
                NavigationStack(path: searchBinding) {
                    LibrarySearchTabView(
                        workspace: workspace,
                        queryText: $phoneSearchText,
                        zoomNamespace: searchZoomNS,
                        activeWorkID: $searchActiveWorkID,
                        onOpenFeed: { route in pushFeed(route, onto: $searchPath) },
                        onOpenAuthor: { author in searchPath.append(.author(author)) },
                        onOpenCollection: { id in
                            router.syncPoppedDestination(.collection(id))
                            searchPath.append(.collection(id))
                        }
                    )
                    .navigationDestination(for: PhoneStackRoute.self) { route in
                        phoneStackDestination(route, tab: .search, path: searchBinding, zoomNS: searchZoomNS, activeWorkID: $searchActiveWorkID)
                    }
                }
                .searchable(text: $phoneSearchText, prompt: "搜索文案、作者、话题或编号")
            }
        }
        .tabViewSearchActivation(.searchTabSelection)
        .tabBarMinimizeBehavior(.onScrollDown)

        Group {
            if #available(iOS 26.1, *) {
                tabs.tabViewBottomAccessory(isEnabled: hasPhoneAccessory) { phoneAccessory }
            } else {
                tabs.tabViewBottomAccessory { if hasPhoneAccessory { phoneAccessory } }
            }
        }
        .sheet(isPresented: $accountPickerPresented) {
            AccountSwitcherView(workspace: workspace) { accountPickerPresented = false }
                .presentationDetents([.medium, .large])
        }
    }

    private func pushFeed(_ route: PushedFeedRoute, onto path: Binding<[PhoneStackRoute]>) {
        activeWorkIDByFeed[route.id] = route.seed.anchorWorkID
        path.wrappedValue.append(.feed(route))
    }

    private var hasPhoneAccessory: Bool {
        if activePhoneTab == .feed && feedPath.isEmpty { return false }
        return session.connectionState.canReconnect || hasStorageAccessory || hasSyncAccessory
    }

    private var hasStorageAccessory: Bool {
        workspace.storageOperationActive && !(activePhoneTab == .profile && profilePath.last == .hubRoute(.settings(.storage)))
    }

    private var hasSyncAccessory: Bool {
        !workspace.scopedJobs.isEmpty || !workspace.runningDownloads.isEmpty || !workspace.liveDownloads.isEmpty
    }

    @ViewBuilder private var phoneAccessory: some View {
        if session.connectionState.canReconnect {
            Button {
                Task { await session.sse.reconnect() }
            } label: {
                Label("实时连接中断 · 重连", systemImage: "wifi.exclamationmark")
                    .font(.caption).foregroundStyle(VaultColors.warnText)
            }.buttonStyle(.plain)
        } else if hasStorageAccessory {
            Button { router.openSettings(.storage(.migration)) } label: {
                Label(storageAccessoryTitle, systemImage: "externaldrive").vaultNumber(.caption)
            }.buttonStyle(.plain)
        } else if hasSyncAccessory {
            Button { router.openJobs(.activeDownloads) } label: {
                VaultLiveProgress(workspace: workspace, compact: true).padding(.horizontal)
            }.buttonStyle(.plain)
        }
    }

    private var storageAccessoryTitle: String {
        guard let migration = workspace.storageStatus?.activeMigration?.summary else { return "正在迁移媒体库" }
        if migration.cleanupStatus == .running { return "正在清理原媒体库" }
        if let percent = StorageProgressMath.migrationPercent(migration, live: session.migrationProgress.progress(for: migration.id)?.event) {
            return "正在迁移媒体库 · \(percent)%"
        }
        return "正在迁移媒体库"
    }

    private func pushOnCurrentTab(_ route: PhoneStackRoute) {
        switch activePhoneTab {
        case .feed:
            if feedPath.last != route { feedPath.append(route) }
        case .creators:
            if creatorPath.last != route { creatorPath.append(route) }
        case .profile:
            if profilePath.last != route { profilePath.append(route) }
        case .search:
            if searchPath.last != route { searchPath.append(route) }
        }
    }

    private func clearFeedAnchors(in path: [PhoneStackRoute]) {
        for route in path {
            if case .feed(let feedRoute) = route {
                activeWorkIDByFeed.removeValue(forKey: feedRoute.id)
            }
        }
    }

    private func syncDestinationForCurrentTop(of tab: PhoneTab) {
        let top: PhoneStackRoute? = switch tab {
        case .feed: feedPath.last
        case .creators: creatorPath.last
        case .profile: profilePath.last
        case .search: searchPath.last
        }
        if let top {
            switch top {
            case .creator(let id): router.syncPoppedDestination(.creator(id))
            case .collection(let id): router.syncPoppedDestination(.collection(id))
            case .hubRoute(.jobs): router.syncPoppedDestination(.jobs)
            case .hubRoute(.events): router.syncPoppedDestination(.jobs)
            case .hubRoute(.unavailable): router.syncPoppedDestination(.unavailable)
            case .hubRoute(.imports): router.syncPoppedDestination(.imports)
            case .hubRoute(.settings): router.syncPoppedDestination(.settings)
            case .hub: router.syncPoppedDestination(.dashboard)
            default: break
            }
        } else {
            switch tab {
            case .creators: router.syncPoppedDestination(.creators)
            case .profile, .feed, .search: router.syncPoppedDestination(.library)
            }
        }
    }

    private func selectPhoneTab(_ tab: PhoneTab) {
        if tab == activePhoneTab {
            switch tab {
            case .feed:
                if feedPath.isEmpty {
                    feedClearScreen = false
                    feedReshuffleRequest += 1
                } else {
                    clearFeedAnchors(in: feedPath)
                    feedPath.removeAll()
                    feedClearScreen = false
                }
                router.syncPoppedDestination(.library)
            case .creators:
                clearFeedAnchors(in: creatorPath)
                creatorPath.removeAll()
                router.syncPoppedDestination(.creators)
            case .profile:
                router.allowLeavingImport {
                    clearFeedAnchors(in: profilePath)
                    profilePath.removeAll()
                    router.settingsRoute = nil
                    router.syncPoppedDestination(.library)
                }
            case .search:
                clearFeedAnchors(in: searchPath)
                searchPath.removeAll()
                router.syncPoppedDestination(.library)
            }
        } else {
            router.allowLeavingImport {
                activePhoneTab = tab
                syncDestinationForCurrentTop(of: tab)
            }
        }
    }

    @ViewBuilder private func phoneStackDestination(
        _ route: PhoneStackRoute,
        tab: PhoneTab,
        path: Binding<[PhoneStackRoute]>,
        zoomNS: Namespace.ID,
        activeWorkID: Binding<RecordID?>?
    ) -> some View {
        switch route {
        case .feed(let feedRoute):
            let perFeedWorkID = Binding<RecordID?>(
                get: { activeWorkIDByFeed[feedRoute.id] ?? feedRoute.seed.anchorWorkID },
                set: { newID in
                    if let newID {
                        activeWorkIDByFeed[feedRoute.id] = newID
                        activeWorkID?.wrappedValue = newID
                    }
                }
            )
            let isFeedActive = tab == activePhoneTab
                && path.wrappedValue.last == .feed(feedRoute)
                && authorized
                && router.sheet == nil
                && router.workPresentation == nil
            let view = ImmersiveFeedView(
                workspace: workspace,
                seed: feedRoute.seed,
                isActive: isFeedActive,
                contextTitle: feedRoute.contextTitle,
                activeWorkID: perFeedWorkID,
                onClose: {
                    if !path.wrappedValue.isEmpty { path.wrappedValue.removeLast() }
                },
                onOpenCreator: { id in path.wrappedValue.append(.creator(id)) },
                onOpenAuthor: { author in path.wrappedValue.append(.author(author)) }
            )
            .toolbar(.hidden, for: .navigationBar)
            .toolbar(.hidden, for: .tabBar)
            if let prefix = feedRoute.zoomSourcePrefix, !reduceMotion {
                let targetID = activeWorkIDByFeed[feedRoute.id] ?? feedRoute.seed.anchorWorkID
                let validID = feedRoute.seed.initialItems.contains(where: { $0.id == targetID })
                    ? targetID
                    : feedRoute.seed.anchorWorkID
                view.navigationTransition(.zoom(sourceID: "\(prefix)-\(validID)", in: zoomNS))
            } else {
                view
            }

        case .author(let author):
            AuthorArchiveView(
                workspace: workspace,
                author: author,
                zoomNamespace: zoomNS,
                activeWorkID: activeWorkID,
                onOpenFeed: { feedRoute in pushFeed(feedRoute, onto: path) },
                onSubscribedCreator: { creatorID in
                    if !path.wrappedValue.isEmpty { path.wrappedValue[path.wrappedValue.count - 1] = .creator(creatorID) }
                    else { path.wrappedValue.append(.creator(creatorID)) }
                }
            )
            .toolbar(.hidden, for: .tabBar)

        case .creator(let id):
            CreatorDetailView(
                workspace: workspace,
                creatorID: id,
                onOpenFeed: { feedRoute in pushFeed(feedRoute, onto: path) },
                onOpenAuthor: { author in path.wrappedValue.append(.author(author)) },
                zoomNamespace: zoomNS,
                activeWorkID: activeWorkID
            )
            .toolbar(.hidden, for: .tabBar)

        case .collection(let id):
            mainPage(.collection(id))

        case .hub:
            VaultHubView(
                workspace: workspace,
                serverName: serverName,
                openServers: openServers,
                accountIndicator: accountSettingsIndicator,
                storageIndicator: storageSettingsIndicator,
                onSelectRoute: { hubRoute in
                    switch hubRoute {
                    case .jobs: router.syncPoppedDestination(.jobs)
                    case .events: router.syncPoppedDestination(.jobs)
                    case .unavailable: router.syncPoppedDestination(.unavailable)
                    case .imports: router.syncPoppedDestination(.imports)
                    case .settings: router.syncPoppedDestination(.settings)
                    case .analytics: break
                    }
                    path.wrappedValue.append(.hubRoute(hubRoute))
                }
            )
            .toolbar(.hidden, for: .tabBar)

        case .hubRoute(let hubRoute):
            phoneHubDestination(hubRoute)
                .toolbar(.hidden, for: .tabBar)
        }
    }

    @ViewBuilder private func phoneHubDestination(_ route: PhoneHubRoute) -> some View {
        switch route {
        case .jobs: mainPage(.jobs)
        case .events:
            EventsFeedPanel(workspace: workspace, standaloneList: true)
                .navigationTitle("系统事件")
                .navigationBarTitleDisplayMode(.inline)
        case .unavailable: mainPage(.unavailable)
        case .imports: mainPage(.imports)
        case .analytics: ArchiveAnalyticsView(workspace: workspace)
        case .settings(let section): phoneSettings(section)
        }
    }

    private func phoneSettings(_ section: SettingsSection) -> some View {
        let route = Binding(get: { router.settingsRoute }, set: { router.settingsRoute = $0 })
        return SettingsSectionContent(workspace: workspace, section: section, route: route,
                                      request: router.settingsRequest, logout: requestLogout)
            .navigationTitle(section.rawValue)
    }

    /// Only surface a red badge on the tab bar for genuinely critical issues requiring manual user action.
    private var profileCriticalBadge: String? {
        if workspace.storageOffline || workspace.writePause == .storageUnavailable(readOnly: true) {
            return "!"
        }
        let criticalAccounts = workspace.accounts.filter { !$0.isArchived && $0.authStatus.severity >= 3 }.count
        if criticalAccounts > 0 {
            return criticalAccounts.formatted()
        }
        return nil
    }
    #endif

    private func mainPage(_ destination: VaultDestination) -> some View {
        Group {
            if case .creator = destination { page(destination) }
            else { page(destination).navigationTitle(pageTitle(destination)) }
        }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(VaultColors.vaultCanvas.ignoresSafeArea())
            .scrollEdgeEffectStyle(.soft, for: .top)
            .safeAreaInset(edge: .top, spacing: 0) {
                if compact, destination.inheritsAccountScope, router.libraryFilter.source != .localImport,
                   let account = workspace.selectedAccount {
                    AccountScopeStrip(account: account, switchAccount: { accountPickerPresented = true },
                                      clear: { workspace.chooseAccount(nil) })
                }
            }
    }

    @ViewBuilder private func page(_ destination: VaultDestination) -> some View {
        switch destination {
        case .dashboard: DashboardView(workspace: workspace)
        case .library, .unavailable:
            LibraryView(workspace: workspace, destination: destination).id(destination)
        case .collection(let id): CollectionDetailView(workspace: workspace, collectionID: id).id(id)
        case .collections: CollectionsView(workspace: workspace)
        case .creators: CreatorsView(workspace: workspace)
        case .creator(let id): CreatorDetailView(workspace: workspace, creatorID: id).id(id)
        case .imports: ImportView(workspace: workspace)
        case .jobs: JobsConsoleView(workspace: workspace, compact: compact)
        case .settings: SettingsView(workspace: workspace, logout: requestLogout)
        }
    }

    private var brand: some View {
        Menu {
            ForEach(app.registry.profiles) { profile in
                Button {
                    if profile.id != session.profile.id {
                        router.allowLeavingImport(serverChange: true) {
                            Task {
                                do { try await app.select(profile.id) }
                                catch { router.notify(vaultErrorMessage(error), tone: .danger) }
                            }
                        }
                    }
                } label: {
                    if profile.id == session.profile.id { Label(profile.name, systemImage: "checkmark") }
                    else { Text(profile.name) }
                }
            }
            Divider()
            Button("管理服务器", systemImage: "server.rack", action: openServers)
        } label: {
            HStack(spacing: VaultSpacing.sm) {
                Image(systemName: "shield.checkered")
                    .foregroundStyle(VaultColors.accentText).font(.title3)
                    .frame(width: 36, height: 36)
                    .background(VaultColors.accentSoft, in: .rect(cornerRadius: VaultRadius.md))
                VStack(alignment: .leading, spacing: 3) {
                    Text("dy-vault").font(.headline)
                    HStack(spacing: 4) {
                        Text(serverName).lineLimit(1)
                        Text("v\(session.health?.version ?? session.profile.lastKnownServerVersion ?? Bundle.main.vaultVersion)")
                            .font(.caption2.monospaced())
                    }
                }
                Spacer(minLength: 0)
            }
            .foregroundStyle(VaultColors.textPrimary)
        }
        .menuStyle(.borderlessButton)
        .accessibilityLabel("切换服务器，当前为 \(serverName)")
    }

    private var accountButton: some View {
        Button {
            accountPickerPresented = true
        } label: {
            HStack(spacing: 5) {
                if let account = workspace.selectedAccount {
                    VaultAccountBadge(account: account, iconOnly: compact)
                } else {
                    Image(systemName: "person.2")
                    if !compact { Text("全部账号") }
                }
                if let status = workspace.worstAccountStatus, status.severity >= 3 {
                    StatusIndicator(status: status.presentation)
                }
                if !compact { Spacer(); Image(systemName: "chevron.up.chevron.down").font(.caption2) }
            }
            .vaultHitTarget()
        }
        .buttonStyle(.plain)
        .accessibilityLabel("切换账号视角")
        .accessibilityValue(workspace.selectedAccount?.displayName ?? "全部账号")
    }

    private var sidebarFooter: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.sm) {
            if workspace.accounts.count == 1 && !workspace.showAccountContext, let account = workspace.accounts.first {
                HStack {
                    Button {
                        router.openSettings(.account(account.id))
                    } label: {
                        HStack { VaultAccountBadge(account: account); Spacer(); StatusIndicator(status: account.authStatus.presentation) }
                    }
                    Button("新增账号", systemImage: "plus") { router.openSettings(.newAccount) }.labelStyle(.vaultIcon)
                }.buttonStyle(.plain).font(.caption)
            }
            let state = session.connectionState
            Button {
                Task { await session.sse.reconnect() }
            } label: {
                HStack(spacing: VaultSpacing.xs) {
                    StatusIndicator(status: state.presentation)
                    Text(state.presentation.title)
                }
            }
            .buttonStyle(.plain)
            .disabled(!state.canReconnect)
            .font(.caption2)
            .foregroundStyle(VaultColors.textSecondary)
            HStack {
                VaultThemePicker(compact: true)
                if session.profile.authMethod != .local {
                    Button(session.profile.authMethod == .apiKey ? "断开连接" : "退出登录",
                           systemImage: "rectangle.portrait.and.arrow.right", action: requestLogout)
                        .labelStyle(.vaultIcon)
                }
            }
        }
        .padding(.horizontal, VaultSpacing.lg)
        .padding(.vertical, VaultSpacing.sm)
        .background(reduceTransparency ? VaultColors.glassCanvasSolid : Color.clear)
    }

    private func navRow(_ destination: VaultDestination, title: String? = nil, includeEvents: Bool = true) -> some View {
        HStack {
            Label(title ?? destination.title, systemImage: destination.icon)
                .symbolVariant(.none)
                .foregroundStyle(destination == .unavailable ? VaultColors.preservedText : VaultColors.textPrimary)
            Spacer(minLength: 0)
            switch destination {
            case .dashboard:
                if workspace.overviewWarning {
                    StatusIndicator(status: .init("需关注", .warn, "exclamationmark.circle.fill"))
                        .accessibilityHidden(false).accessibilityLabel("有待关注事项")
                }
            case .library: count(workspace.stats?.totalWorks)
            case .unavailable:
                if let value = workspace.stats?.unavailableWorks, value > 0 { count(value) }
            case .collections: count(workspace.stats?.totalCollections)
            case .creators:
                if let value = workspace.stats?.totalCreators, value > 0 { count(value) }
            case .imports:
                if let status = workspace.activeImportStatus {
                    let ready = status == .previewReady
                    StatusIndicator(status: .init(ready ? "待预检" : "正在导入", ready ? .warn : .progress,
                                                  ready ? "clock" : "arrow.down.circle"))
                        .accessibilityHidden(false).accessibilityLabel(ready ? "待预检" : "正在导入")
                }
            case .jobs:
                if session.selectedAccountID == nil && workspace.runningSyncAccounts > 1 {
                    count(Int64(workspace.runningSyncAccounts))
                } else if !workspace.scopedJobs.isEmpty {
                    StatusIndicator(status: JobStatus.running.presentation)
                        .accessibilityHidden(false).accessibilityLabel("有进行中的任务")
                } else if includeEvents { eventBadge }
            case .settings:
                settingsBadge(settingsIndicator)
            case .collection, .creator: EmptyView()
            }
        }
    }

    private var settingsIndicator: StatusPresentation? {
        if let storage = storageSettingsIndicator, storage.tone != .ok { return storage }
        return accountSettingsIndicator ?? storageSettingsIndicator
    }

    private var storageSettingsIndicator: StatusPresentation? {
        if workspace.storageOffline { return .init("媒体库离线", .danger, "externaldrive.badge.xmark") }
        if workspace.writePause == .storageUnavailable(readOnly: true) {
            return .init("媒体库只读", .warn, "lock")
        }
        if workspace.storageOperationActive { return .init("存储操作进行中", .progress, "externaldrive") }
        if let result = workspace.unreadStorageResult, storageResultIssue(migration: result) != nil {
            return .init("存储操作结果需要关注", .warn, "externaldrive.badge.exclamationmark")
        }
        if workspace.unreadStorageResult != nil { return .init("有新存储操作结果", .ok, "checkmark.circle") }
        return nil
    }

    private var accountSettingsIndicator: StatusPresentation? {
        guard let status = workspace.accountWithWorstStatus?.authStatus, status != .active else { return nil }
        return status.presentation
    }

    @ViewBuilder private func settingsBadge(_ status: StatusPresentation?) -> some View {
        if let status {
            StatusIndicator(status: status)
                .accessibilityHidden(false).accessibilityLabel(status.title)
        }
    }

    @ViewBuilder private var eventBadge: some View {
        if let badge = VaultFormat.badge(workspace.stats?.unacknowledgedEvents ?? 0) {
            Text(badge).vaultNumber(.caption2).foregroundStyle(VaultColors.dangerText)
                .accessibilityLabel("\(badge) 条未读事件")
        }
    }

    private func count(_ value: Int64?) -> some View {
        Text(value?.formatted() ?? "").vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
    }

    @ToolbarContentBuilder private func toolbar(compact: Bool) -> some ToolbarContent {
        #if os(iOS)
        if compact && workspace.showAccountContext {
            ToolbarItem(placement: .topBarLeading) { accountButton }
        }
        #endif
        if !compact {
            ToolbarItem(placement: .primaryAction) {
                VaultGlassGroup {
                    HStack(spacing: VaultSpacing.sm) {
                        Button { router.openJobs(.overview) } label: {
                            HStack(spacing: 5) {
                                StatusIndicator(status: workspace.scopedJobs.isEmpty ? session.connectionState.presentation : JobStatus.running.presentation)
                                Text(workspace.syncLabel).vaultNumber(.caption).lineLimit(1)
                            }
                            .padding(.horizontal, 8)
                            .vaultHitTarget()
                            .vaultGlass(in: Capsule(), interactive: true)
                        }.buttonStyle(.plain)
                        QuickSyncControl(workspace: workspace, iconOnly: true)
                            .buttonStyle(.plain)
                            .vaultGlass(in: Capsule(), interactive: true)
                    }
                }
            }
            .sharedBackgroundVisibility(.hidden)
        }
        ToolbarItemGroup(placement: .primaryAction) {
            if compact {
                Button {
                    router.focusSearch()
                } label: {
                    Image(systemName: "magnifyingglass").vaultHitTarget()
                }
                .accessibilityLabel("搜索")
            } else {
                if session.connectionState == .reconnecting || session.connectionState == .fallbackPolling {
                    Button("重连", systemImage: "wifi.exclamationmark") { Task { await session.sse.reconnect() } }
                        .foregroundStyle(VaultColors.warnText)
                }
            }
            Button { router.openEvents() } label: {
                Image(systemName: "bell")
                    .vaultHitTarget()
                    .overlay(alignment: .topTrailing) {
                        if let badge = VaultFormat.badge(workspace.stats?.unacknowledgedEvents ?? 0) {
                            Text(badge).vaultNumber(.caption2.bold())
                                .foregroundStyle(.white).padding(4)
                                .background(VaultColors.dangerSolid, in: .capsule)
                                .allowsHitTesting(false)
                        }
                    }
            }
            .accessibilityLabel("系统事件")
            .accessibilityValue("\(workspace.stats?.unacknowledgedEvents ?? 0) 条未读")
        }
        ToolbarItem(placement: .primaryAction) {
            Button { router.openIngest() } label: {
                if compact { Image(systemName: "plus").vaultHitTarget() }
                else { Label("单链归档", systemImage: "plus").vaultHitTarget() }
            }
            .accessibilityLabel("单链归档")
            .vaultGlassButton(prominent: true)
        }
        .sharedBackgroundVisibility(.hidden)
    }

    private func pageTitle(_ destination: VaultDestination) -> String {
        if case .collection(let id) = destination {
            return workspace.collections.first { $0.id == id }?.name ?? "收藏夹作品"
        }
        return destination.title
    }

    private func isLibrary(_ destination: VaultDestination) -> Bool {
        switch destination {
        case .library, .unavailable, .collection, .creator: true
        default: false
        }
    }

    @ViewBuilder private func sheetContent(_ sheet: VaultSheet) -> some View {
        switch sheet {
        case .ingest: IngestSheet(workspace: workspace)
        case .addCreator: AddCreatorSheet(workspace: workspace)
        case .events: EventCenterSheet(workspace: workspace)
        case .accounts: AccountSwitcherView(workspace: workspace) { router.sheet = nil }
        case .workDetail:
            if let id = router.workID {
                WorkDetailView(workspace: workspace, workID: id, seed: router.detailSeed).id(id)
            }
        case .immersive:
            if let seed = router.feedSeed {
                ImmersiveFeedView(workspace: workspace, seed: seed).id(seed.anchorWorkID)
            }
        case .servers: EmptyView()
        }
    }

    private func openServers() {
        router.allowLeavingImport(serverChange: true) { router.sheet = .servers }
    }

    private func requestLogout() {
        guard session.profile.authMethod != .local else { return }
        router.allowLeavingImport { logoutPresented = true }
    }

    private func probe() async {
        guard !authorized else { probing = false; return }
        probing = true
        defer { probing = false }
        probeError = nil
        do {
            let auth = try await session.probe()
            if auth?.authenticated == true, app.session === session, !app.isUpdating,
               var profile = app.registry.profiles.first(where: { $0.id == session.profile.id }) {
                profile.lastConnectedAt = .now
                profile.lastKnownServerVersion = session.health?.version
                profile.lastKnownAuthMode = session.health?.authMode
                try? await app.saveProfile(profile)
            }
        }
        catch { if !Task.isCancelled { probeError = vaultErrorMessage(error) } }
    }

    private func listenForToasts() async {
        let updates = await session.sse.updates()
        for await update in updates {
            guard !Task.isCancelled else { return }
            if case .event(.eventCreated(let event)) = update, event.level != .info,
               event.acknowledgedAt == nil,
               session.selectedAccountID == nil || event.accountID == session.selectedAccountID || event.accountID == nil {
                let key = "\(event.accountID.map(String.init) ?? "global")|\(event.category.rawValue)|\(event.code)"
                let now = Date.now
                if let last = lastToastByKey[key], now.timeIntervalSince(last) < 60 {
                    continue
                }
                lastToastByKey[key] = now
                let prefix = session.selectedAccountID == nil && workspace.showAccountContext
                    ? workspace.account(event.accountID).map { "\($0.displayName) · " } ?? "" : ""
                let localized = ErrorMessageCatalog.message(for: event.code, fallback: event.message)
                router.notify(prefix + localized, tone: event.level.presentation.tone)
            }
        }
    }
}

private struct VaultSearchModifier: ViewModifier {
    @Binding var text: String
    @Binding var presented: Bool
    let inlineChanges: Bool
    var placement: SearchFieldPlacement = .toolbar
    let submit: () -> Void

    func body(content: Content) -> some View {
        content
            .searchable(text: $text, isPresented: $presented, placement: placement, prompt: "搜索文案、作者、话题或编号…")
            .onSubmit(of: .search, submit)
            .task(id: text) {
                guard inlineChanges else { return }
                do { try await Task.sleep(for: .milliseconds(280)) }
                catch { return }
                if !Task.isCancelled { submit() }
            }
    }
}

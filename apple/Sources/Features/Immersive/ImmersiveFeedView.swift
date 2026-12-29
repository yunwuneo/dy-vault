import DyVaultCore
import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

let immersiveCloseIcon = {
    #if os(macOS)
    "xmark"
    #else
    "chevron.left"
    #endif
}()

struct ImmersiveFeedView: View {
    let workspace: VaultWorkspace
    let seed: FeedSeed
    var isRootTab = false
    var rootSource: Binding<RootFeedSource>? = nil
    var rootOrder: RootFeedOrder? = nil
    var onToggleRootOrder: (() -> Void)? = nil
    var onReshuffleRootFeed: (() -> Void)? = nil
    var isActive = true
    var externalClearScreen: Binding<Bool>? = nil
    var contextTitle: String? = nil
    var hasStaleUpdate = false
    var onRefreshRootFeed: (() -> Void)? = nil
    var activeWorkID: Binding<RecordID?>? = nil
    var onSaveSeed: ((FeedSeed) -> Void)? = nil
    var onClose: (() -> Void)? = nil
    var onOpenCreator: ((RecordID) -> Void)? = nil
    var onOpenAuthor: ((AuthorRoute) -> Void)? = nil

    @AppStorage(ImmersivePreferences.mutedKey) private var muted = false
    @State private var engine: ImmersiveFeedEngine?
    @State private var resumeSeed: FeedSeed?
    @State private var issue: String?
    @State private var revision = 0

    private var effectiveSeed: FeedSeed {
        if let resumeSeed, resumeSeed.filter == seed.filter {
            return resumeSeed
        }
        return seed
    }

    var body: some View {
        Group {
            if let engine {
                ImmersiveDeck(
                    workspace: workspace,
                    seed: effectiveSeed,
                    engine: engine,
                    isRootTab: isRootTab,
                    rootSource: rootSource,
                    rootOrder: rootOrder,
                    onToggleRootOrder: onToggleRootOrder,
                    onReshuffleRootFeed: onReshuffleRootFeed,
                    isActive: isActive,
                    externalClearScreen: externalClearScreen,
                    contextTitle: contextTitle,
                    hasStaleUpdate: hasStaleUpdate,
                    onRefreshRootFeed: onRefreshRootFeed,
                    activeWorkID: activeWorkID,
                    onSaveSeed: { saved in
                        resumeSeed = saved
                        onSaveSeed?(saved)
                    },
                    onClose: onClose,
                    onOpenCreator: onOpenCreator,
                    onOpenAuthor: onOpenAuthor
                )
            } else if let issue {
                VaultEmptyState(title: "无法打开沉浸式刷库", icon: "play.rectangle.on.rectangle", description: issue) {
                    Button("重试") { revision += 1 }
                    if !isRootTab {
                        Button("返回") { (onClose ?? workspace.router.closeWorkPresentation)() }
                    }
                }
            } else {
                ProgressView("正在打开刷库…")
                    .tint(.white)
                    .overlay(alignment: .topLeading) {
                        if !isRootTab {
                            Button(action: { (onClose ?? workspace.router.closeWorkPresentation)() }) {
                                Image(systemName: immersiveCloseIcon)
                                    .font(.system(size: 19, weight: .semibold))
                                    .foregroundStyle(.white)
                                    .vaultHitTarget()
                            }
                            .buttonStyle(.plain)
                            .padding(.horizontal, 12)
                            .padding(.top, 8)
                            .accessibilityLabel("返回")
                        }
                    }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black.ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        .task(id: revision) {
            issue = nil
            do {
                let targetSeed = effectiveSeed
                let result = try await workspace.session.makeFeed(seed: targetSeed, initiallyMuted: muted)
                guard !Task.isCancelled else { result.teardown(); return }
                result.setBackgrounded(!isActive)
                engine = result
            } catch {
                if !Task.isCancelled { issue = vaultErrorMessage(error) }
            }
        }
        .onChange(of: isActive) { _, active in
            if active, engine?.isStopped == true {
                revision += 1
            }
        }
        .onDisappear { engine?.teardown(); engine = nil }
    }
}

private struct ImmersiveDeck: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @AppStorage(ImmersivePreferences.fillKey) private var smartFill = false
    @AppStorage(ImmersivePreferences.advanceKey) private var autoAdvance = false
    @AppStorage(ImmersivePreferences.playbackRateKey) private var playbackRate: Double = 1.0
    @FocusState private var focused: Bool

    let workspace: VaultWorkspace
    let seed: FeedSeed
    let engine: ImmersiveFeedEngine
    let isRootTab: Bool
    var rootSource: Binding<RootFeedSource>?
    var rootOrder: RootFeedOrder?
    var onToggleRootOrder: (() -> Void)?
    var onReshuffleRootFeed: (() -> Void)?
    let isActive: Bool
    var externalClearScreen: Binding<Bool>?
    let contextTitle: String?
    let hasStaleUpdate: Bool
    let onRefreshRootFeed: (() -> Void)?
    var activeWorkID: Binding<RecordID?>?
    let onSaveSeed: (FeedSeed) -> Void
    var onClose: (() -> Void)?
    var onOpenCreator: ((RecordID) -> Void)?
    var onOpenAuthor: ((AuthorRoute) -> Void)?

    @State private var position: RecordID?
    @State private var zoom: CGFloat = 1
    @State private var internalClearScreen = false
    @State private var activeSheet: ImmersiveSheetTab?
    @State private var showInspector = false
    @State private var inspectorTab: WorkInspectorTab = .overview
    @State private var rawExpanded = false
    @State private var rawVariant: RawVariant = .latest
    @State private var attempts: Set<RecordID> = []
    @State private var exited = false
    @State private var hasReportedInitial = false
    @State private var captionBounds: CGRect?
    @State private var pendingInteractions: Set<RecordID> = []

    init(
        workspace: VaultWorkspace,
        seed: FeedSeed,
        engine: ImmersiveFeedEngine,
        isRootTab: Bool,
        rootSource: Binding<RootFeedSource>?,
        rootOrder: RootFeedOrder? = nil,
        onToggleRootOrder: (() -> Void)? = nil,
        onReshuffleRootFeed: (() -> Void)? = nil,
        isActive: Bool,
        externalClearScreen: Binding<Bool>?,
        contextTitle: String?,
        hasStaleUpdate: Bool,
        onRefreshRootFeed: (() -> Void)?,
        activeWorkID: Binding<RecordID?>?,
        onSaveSeed: @escaping (FeedSeed) -> Void,
        onClose: (() -> Void)?,
        onOpenCreator: ((RecordID) -> Void)?,
        onOpenAuthor: ((AuthorRoute) -> Void)?
    ) {
        self.workspace = workspace
        self.seed = seed
        self.engine = engine
        self.isRootTab = isRootTab
        self.rootSource = rootSource
        self.rootOrder = rootOrder
        self.onToggleRootOrder = onToggleRootOrder
        self.onReshuffleRootFeed = onReshuffleRootFeed
        self.isActive = isActive
        self.externalClearScreen = externalClearScreen
        self.contextTitle = contextTitle
        self.hasStaleUpdate = hasStaleUpdate
        self.onRefreshRootFeed = onRefreshRootFeed
        self.activeWorkID = activeWorkID
        self.onSaveSeed = onSaveSeed
        self.onClose = onClose
        self.onOpenCreator = onOpenCreator
        self.onOpenAuthor = onOpenAuthor
        _position = State(initialValue: seed.anchorWorkID)
    }

    private var clearScreenBinding: Binding<Bool> {
        externalClearScreen ?? $internalClearScreen
    }

    private var clearScreen: Bool {
        clearScreenBinding.wrappedValue
    }

    private var current: WorkSummary { engine.items[engine.rawIndex] }
    private var settled: Bool { engine.rawIndex == engine.settledIndex }
    private var detail: WorkDetail? { engine.details[current.id] }
    private var slot: AVPlayerSlot? { settled ? engine.playerSlot(for: current.id) as? AVPlayerSlot : nil }
    private var album: AlbumPresentation? { detail.map { LiveAlbumMatcher.build(from: $0.mediaAssets) } }
    private var exportAsset: AssetView? {
        if current.workType == .video {
            return detail?.mediaAssets.first { $0.role == .videoPrimary && $0.status == .ready }
        }
        if let album, album.slides.indices.contains(engine.slideIndex), album.slides[engine.slideIndex].image.status == .ready {
            return album.slides[engine.slideIndex].image
        }
        return nil
    }
    private var compact: Bool {
        #if os(iOS)
        return sizeClass == .compact
        #else
        return false
        #endif
    }

    var body: some View {
        Group {
            if compact {
                deck
                    .sheet(item: $activeSheet) { tab in
                        let tabBinding = Binding(
                            get: { activeSheet ?? tab },
                            set: { activeSheet = $0 }
                        )
                        ImmersiveBottomSheet(
                            workspace: workspace,
                            work: detail?.summary ?? current,
                            detail: detail,
                            failedDetail: engine.failedDetails.contains(current.id),
                            controls: controls,
                            album: album,
                            exportAsset: exportAsset,
                            selectedTab: tabBinding,
                            inspectorTab: $inspectorTab,
                            rawExpanded: $rawExpanded,
                            rawVariant: $rawVariant,
                            autoAdvance: $autoAdvance,
                            smartFill: $smartFill,
                            clearScreen: clearScreenBinding,
                            playbackRate: $playbackRate,
                            rootOrder: isRootTab ? rootOrder : nil,
                            onToggleRootOrder: isRootTab ? onToggleRootOrder : nil,
                            onReshuffleRootFeed: isRootTab ? onReshuffleRootFeed : nil,
                            interactionPending: pendingInteractions.contains(current.id),
                            onToggleLike: { toggleCurrentLike() },
                            onToggleBookmark: { toggleCurrentBookmark() },
                            onSyncInteraction: { syncCurrentInteraction() },
                            closeSheet: { activeSheet = nil },
                            openAuthor: {
                                activeSheet = nil
                                openAuthorProfile()
                            },
                            retryDetail: { engine.invalidate(workID: current.id) },
                            navigateAway: {
                                activeSheet = nil
                                closeForNavigation()
                            }
                        )
                    }
            } else {
                deck.inspector(isPresented: $showInspector) {
                    inspector.inspectorColumnWidth(min: 340, ideal: 400, max: 480)
                }
            }
        }
        .focusable().focused($focused).focusEffectDisabled()
        .task { focused = true }
        .onKeyPress(keys: [.upArrow, .downArrow, .leftArrow, .rightArrow, .space, .escape, "j", "k", "m", "l", "i", "f", "r"]) {
            key($0)
        }
        .onChange(of: position) { _, id in
            guard let id, let index = engine.items.firstIndex(where: { $0.id == id }) else { return }
            engine.select(index: index)
        }
        .onChange(of: engine.rawIndex) {
            captionBounds = nil
            zoom = 1
            rawExpanded = false
            rawVariant = .latest
            inspectorTab = .overview
            activeWorkID?.wrappedValue = current.id
        }
        .onAppear {
            if !hasReportedInitial {
                hasReportedInitial = true
                if activeWorkID?.wrappedValue == nil {
                    activeWorkID?.wrappedValue = current.id
                }
            }
        }
        .onChange(of: PlaybackKey(slot: slot.map(ObjectIdentifier.init), workID: current.id,
                                  assetID: detail?.mediaAssets.first(where: { $0.role == .videoPrimary })?.id,
                                  epoch: engine.authEpoch), initial: true) {
            wireAutoAdvance()
            if current.workType == .video, let slot {
                slot.setPlaybackRate(Float(playbackRate))
            }
        }
        .onChange(of: playbackRate) { _, newRate in
            if current.workType == .video, let slot {
                slot.setPlaybackRate(Float(newRate))
            }
        }
        .onChange(of: phase == .active && isActive, initial: true) { _, active in
            guard !exited else { return }
            engine.setBackgrounded(!active)
        }
        .onChange(of: engine.authEpoch) { attempts = [] }
        #if os(iOS)
        .modifier(WorkAudioSessionModifier(audible: audible, pause: { engine.setUserPaused(true) }))
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didReceiveMemoryWarningNotification)) { _ in
            engine.trimForMemoryPressure()
        }
        .sensoryFeedback(.impact(flexibility: .soft), trigger: engine.settledIndex)
        #endif
        .onDisappear {
            saveCurrentSnapshot()
            if !exited, !isRootTab, workspace.router.feedSeed?.anchorWorkID == seed.anchorWorkID,
               workspace.session.authState == .authenticated {
                rememberPosition()
            }
            engine.teardown()
        }
        .accessibilityAction(named: "上一条作品") { _ = step(-1) }
        .accessibilityAction(named: "下一条作品") { _ = step(1) }
        .accessibilityAction(named: "播放或暂停") { togglePlayback() }
        .accessibilityAction(named: "静音或取消静音") { engine.setGlobalMuted(!engine.audio.globalMuted) }
        .accessibilityAction(named: "展开作品详情") { openDetail() }
        .accessibilityAction(named: "点赞或取消点赞") { toggleCurrentLike() }
        .accessibilityAction(named: "收藏或取消收藏") { toggleCurrentBookmark() }
        .accessibilityAction(named: "切换清屏模式") { clearScreenBinding.wrappedValue.toggle() }
    }

    private var deck: some View {
        // Inner media stage ignores safe area for 100% edge-to-edge OLED playback with zero jump on clearScreen.
        GeometryReader { geometry in
            ScrollViewReader { reader in
                ScrollView(.vertical) {
                    LazyVStack(spacing: 0) {
                        ForEach(engine.items) { work in
                            let active = work.id == current.id && settled
                            ImmersiveItemView(
                                workspace: workspace,
                                work: engine.details[work.id]?.summary ?? work,
                                detail: active ? engine.details[work.id] : nil,
                                active: active,
                                failed: engine.failedDetails.contains(work.id),
                                slide: active ? slideBinding : .constant(0),
                                zoom: active ? $zoom : .constant(1),
                                controls: active ? controls : .init(),
                                showRaw: showRaw,
                                tap: { handleStageTap() },
                                onSwipePastEnd: { openAuthorProfile() },
                                retry: { engine.invalidate(workID: work.id) }
                            )
                            .frame(width: geometry.size.width, height: geometry.size.height)
                            .id(work.id)
                        }
                    }
                    .scrollTargetLayout()
                }
                .scrollTargetBehavior(.paging)
                .scrollPosition(id: $position, anchor: .center)
                .scrollDisabled(zoom > 1.05)
                .scrollIndicators(.hidden)
                .simultaneousGesture(
                    DragGesture(minimumDistance: 24)
                        .onEnded { value in
                            handleHorizontalSwipe(value)
                        }
                )
                .onAppear { reader.scrollTo(position ?? seed.anchorWorkID, anchor: .center) }
            }
        }
        .ignoresSafeArea()
        .background(Color.black.ignoresSafeArea())
        .overlay {
            // Outer overlay respects safe area so chrome stays rock steady when Tab Bar hides/shows.
            ImmersiveOverlayView(
                workspace: workspace,
                engine: engine,
                seed: seed,
                work: detail?.summary ?? current,
                detail: detail,
                controls: controls,
                isRootTab: isRootTab,
                rootSource: rootSource,
                rootOrder: rootOrder,
                onToggleRootOrder: onToggleRootOrder,
                onReshuffleRootFeed: onReshuffleRootFeed,
                contextTitle: contextTitle,
                hasStaleUpdate: hasStaleUpdate,
                onRefreshRootFeed: onRefreshRootFeed,
                close: close,
                openDetailSheet: openDetail,
                openActionsSheet: openActions,
                openAuthorProfile: openAuthorProfile,
                interactionPending: pendingInteractions.contains(current.id),
                onToggleLike: { toggleCurrentLike() },
                onToggleBookmark: { toggleCurrentBookmark() },
                step: step,
                clearScreen: clearScreenBinding,
                captionBounds: $captionBounds,
                autoAdvance: $autoAdvance,
                smartFill: $smartFill,
                playbackRate: $playbackRate
            )
            .id(current.id)
        }
        #if os(macOS)
        .coordinateSpace(name: "immersiveDeck")
        .background {
            FeedWheelMonitor(enabled: zoom <= 1.05, excluded: captionBounds) { _ = step($0) }
        }
        #endif
        .overlay(alignment: .top) { ToastOverlay(router: workspace.router).padding(.top, 52) }
    }

    private func handleStageTap() {
        if clearScreen {
            withAnimation(reduceMotion ? nil : VaultMotion.feedback) {
                clearScreenBinding.wrappedValue = false
            }
        } else {
            togglePlayback()
        }
    }

    private func handleHorizontalSwipe(_ value: DragGesture.Value) {
        let dx = value.translation.width
        let dy = value.translation.height
        // Left-edge right swipe fallback to close non-root pushed feed when zoom transition isn't available.
        if !isRootTab, value.startLocation.x < 28, dx > 64, abs(dx) > abs(dy) * 1.4, zoom <= 1.05 {
            close()
            return
        }
        // Album horizontal swipes (including past the last slide) are handled by AlbumStageView.
        if current.workType == .imageAlbum || current.workType == .liveAlbum { return }
        guard dx < -64, abs(dx) > abs(dy) * 1.6, zoom <= 1.05 else { return }
        openAuthorProfile()
    }

    private func openDetail() {
        if compact {
            inspectorTab = .overview
            activeSheet = .detail
        } else {
            inspectorTab = .overview
            showInspector = true
        }
    }

    private func openActions() {
        if compact {
            activeSheet = .actions
        } else {
            inspectorTab = .files
            showInspector = true
        }
    }

    private func toggleCurrentLike() {
        let target = detail?.summary ?? current
        let state = target.resolvedInteraction(accountID: workspace.session.selectedAccountID, detail: detail)
        mutateInteraction(work: target, action: .like(!state.liked))
    }

    private func toggleCurrentBookmark() {
        let target = detail?.summary ?? current
        let state = target.resolvedInteraction(accountID: workspace.session.selectedAccountID, detail: detail)
        mutateInteraction(work: target, action: .bookmark(!state.bookmarked))
    }

    private func syncCurrentInteraction() {
        let target = detail?.summary ?? current
        mutateInteraction(work: target, action: .sync)
    }

    private func mutateInteraction(work: WorkSummary, action: WorkInteractionAction) {
        let workID = work.id
        guard !pendingInteractions.contains(workID) else { return }
        if workspace.selectedAccount?.isArchived == true {
            workspace.router.notify("当前所选账号已归档，请切换账号后操作。", tone: .warn)
            return
        }
        let accountID = workspace.session.selectedAccountID
        let previousSummary = engine.items.first(where: { $0.id == workID }) ?? work
        let previousDetail = engine.details[workID]
        pendingInteractions.insert(workID)

        switch action {
        case .like(let next):
            engine.applyOptimisticInteraction(workID: workID, liked: next, bookmarked: nil, accountID: accountID)
        case .bookmark(let next):
            engine.applyOptimisticInteraction(workID: workID, liked: nil, bookmarked: next, accountID: accountID)
        case .sync:
            break
        }

        Task {
            defer { pendingInteractions.remove(workID) }
            do {
                let result: WorkInteractionResult = switch action {
                case .like(let next):
                    try await workspace.session.api.setWorkInteraction(
                        workID,
                        .init(accountID: accountID, liked: next)
                    )
                case .bookmark(let next):
                    try await workspace.session.api.setWorkInteraction(
                        workID,
                        .init(accountID: accountID, bookmarked: next)
                    )
                case .sync:
                    try await workspace.session.api.syncWorkInteraction(
                        workID,
                        .init(accountID: accountID, direction: .auto)
                    )
                }
                engine.applyInteractionResult(result, accountID: accountID)
                let toast = formatInteractionToast(action: action, result: result, workspace: workspace)
                workspace.router.notify(toast.message, tone: toast.tone)
                await workspace.session.invalidations.invalidateSoon([.work(workID), .library, .stats])
            } catch {
                engine.restoreWorkSnapshot(workID: workID, summary: previousSummary, detail: previousDetail)
                if workspace.session.authState == .authenticated && (error as? DyVaultError) != .cancelled {
                    workspace.router.notify(vaultErrorMessage(error), tone: .danger)
                }
            }
        }
    }

    private func openAuthorProfile() {
        let work = detail?.summary ?? current
        saveCurrentSnapshot()
        if let creatorID = detail?.creators.first(where: { $0.state == .present })?.creatorID
            ?? detail?.creators.first?.creatorID {
            if let onOpenCreator {
                engine.setUserPaused(true)
                onOpenCreator(creatorID)
            } else {
                closeForNavigation()
                workspace.router.openCreator(creatorID)
            }
            return
        }
        if let author = AuthorRoute(work: work, detail: detail) {
            if let onOpenAuthor {
                engine.setUserPaused(true)
                onOpenAuthor(author)
            } else {
                closeForNavigation()
                workspace.router.openLibrary(author: author.secUID, authorName: author.nickname)
            }
        } else {
            workspace.router.notify("暂无作者主页信息", tone: .neutral)
        }
    }

    private var inspector: some View {
        VStack(spacing: 0) {
            HStack {
                Text("作品详情").font(.headline)
                Spacer()
                Button("收起检视栏", systemImage: "xmark") { showInspector = false }
                    .labelStyle(.iconOnly).buttonStyle(.plain).vaultHitTarget()
            }.padding(10)
            if let detail {
                WorkInspectorView(
                    workspace: workspace,
                    detail: detail,
                    tab: $inspectorTab,
                    rawExpanded: $rawExpanded,
                    rawVariant: $rawVariant,
                    interactionPending: pendingInteractions.contains(detail.id),
                    onToggleLike: { toggleCurrentLike() },
                    onToggleBookmark: { toggleCurrentBookmark() },
                    onSyncInteraction: { syncCurrentInteraction() },
                    onNavigate: closeForNavigation
                ).id(detail.id)
            } else if engine.failedDetails.contains(current.id) {
                Button("重新加载") { engine.invalidate(workID: current.id) }
            } else { ProgressView("正在载入作品…").padding() }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(VaultColors.surface)
    }

    private var slideBinding: Binding<Int> {
        Binding(get: { engine.slideIndex }, set: { engine.selectSlide($0) })
    }

    private var controls: MediaStageControls {
        .init(video: slot, bgm: engine.bgmSlot as? AVPlayerSlot, muted: engine.audio.globalMuted,
              playing: settled && !engine.isUserPaused, musicPlaying: settled && engine.audio.bgmIsPlaying && !engine.isUserPaused,
              livePlaying: settled && engine.audio.liveIsPlaying,
              isLiveAlbum: settled && engine.isCurrentLiveAlbum,
              slideLocked: settled && engine.isSlideLocked,
              slideProgress: settled ? engine.slideDwellProgress : 0,
              attempted: attempts,
              togglePlay: togglePlayback, toggleMute: { engine.setGlobalMuted(!engine.audio.globalMuted) },
              toggleMusic: {
                  if engine.audio.globalMuted {
                      engine.setGlobalMuted(false)
                      if engine.isUserPaused { engine.setUserPaused(false) }
                      engine.setBGMPlaying(true)
                  } else if engine.isUserPaused {
                      engine.setUserPaused(false)
                      engine.setBGMPlaying(true)
                  } else {
                      engine.setBGMPlaying(!engine.audio.bgmIsPlaying)
                  }
              },
              setLive: { asset in
                  if asset != nil { zoom = 1 }
                  engine.setLiveActive(asset != nil)
              },
              lockSlide: { engine.lockSlide() },
              resumeAutoSlide: { zoom = 1; engine.resumeAutoSlide() },
              attempt: { asset in
                  attempts.insert(asset.id)
                  engine.allowCodecOverride(asset.id)
              })
    }

    private var audible: Bool {
        guard phase == .active, isActive, settled, !engine.isUserPaused, !engine.audio.globalMuted else { return false }
        let hasMusic = engine.audio.bgmAudible && engine.bgmSlot != nil && (engine.bgmSlot as? AVPlayerSlot)?.failure == nil
        let hasVideo = slot != nil && slot?.failure == nil && (current.workType == .video || engine.audio.liveAudible)
        return hasMusic || hasVideo
    }

    private func step(_ direction: Int) -> Bool {
        let index = engine.rawIndex + direction
        guard engine.items.indices.contains(index) else {
            if direction > 0 { engine.loadNextPage() }
            return false
        }
        zoom = 1
        engine.select(index: index)
        withAnimation(reduceMotion ? nil : VaultMotion.snap) { position = engine.items[index].id }
        return true
    }

    private struct PlaybackKey: Equatable {
        let slot: ObjectIdentifier?
        let workID: RecordID
        let assetID: RecordID?
        let epoch: UInt64
    }

    private func wireAutoAdvance() {
        let nextPosition = $position
        let autoAdvanceEnabled = $autoAdvance
        let motion = reduceMotion
        let feed = engine
        let advanceWork: @MainActor () -> Bool = { [weak feed] in
            guard let feed, autoAdvanceEnabled.wrappedValue, feed.rawIndex == feed.settledIndex else { return false }
            let next = feed.rawIndex + 1
            guard feed.items.indices.contains(next) else { feed.loadNextPage(); return false }
            feed.select(index: next)
            withAnimation(motion ? nil : VaultMotion.snap) {
                nextPosition.wrappedValue = feed.items[next].id
            }
            return true
        }
        engine.onAlbumCycleEnd = advanceWork
        guard let slot, current.workType == .video else { return }
        slot.advanceAtEnd = advanceWork
    }

    private func stepSlide(_ direction: Int) {
        guard settled, let detail else { return }
        let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
        if slides.indices.contains(engine.slideIndex + direction) {
            zoom = 1
            engine.selectSlide(engine.slideIndex + direction)
        }
    }

    private func togglePlayback() {
        if current.workType == .video || engine.isCurrentLiveAlbum || album?.bgm != nil {
            engine.setUserPaused(!engine.isUserPaused)
        } else {
            controls.toggleMusic()
        }
    }

    private func key(_ press: KeyPress) -> KeyPress.Result {
        guard press.modifiers.isDisjoint(with: [.command, .control, .option]) else { return .ignored }
        switch press.key {
        case .upArrow, "k": _ = step(-1)
        case .downArrow, "j": _ = step(1)
        case .leftArrow: stepSlide(-1)
        case .rightArrow: stepSlide(1)
        case .space: togglePlayback()
        case "m": engine.setGlobalMuted(!engine.audio.globalMuted)
        case "l":
            if engine.audio.liveIsPlaying { engine.setLiveActive(false) }
            else if let detail {
                let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
                if slides.indices.contains(engine.slideIndex), let live = slides[engine.slideIndex].liveVideo {
                    controls.setLive(live)
                }
            }
        case "i": openDetail()
        case "r":
            if isRootTab && rootOrder == .random { onReshuffleRootFeed?() }
            else { return .ignored }
        case "f":
            #if os(macOS)
            NSApp.keyWindow?.toggleFullScreen(nil)
            #else
            clearScreenBinding.wrappedValue.toggle()
            #endif
        case .escape:
            if activeSheet != nil { activeSheet = nil }
            else if showInspector { showInspector = false }
            else if !isRootTab { close() }
        default: return .ignored
        }
        return .handled
    }

    private func showRaw(_ variant: RawVariant) {
        rawVariant = variant
        rawExpanded = true
        inspectorTab = .files
        if compact { activeSheet = .detail }
        else { showInspector = true }
    }

    private func saveCurrentSnapshot() {
        guard engine.items.indices.contains(engine.rawIndex) else { return }
        let snapshot = FeedSeed(
            filter: seed.filter,
            initialItems: engine.items,
            anchorWorkID: engine.items[engine.rawIndex].id,
            nextCursor: engine.nextCursor,
            totalCount: engine.totalCount,
            allAccountsCount: seed.allAccountsCount
        )
        activeWorkID?.wrappedValue = snapshot.anchorWorkID
        onSaveSeed(snapshot)
    }

    private func rememberPosition() {
        workspace.router.feedReturn = FeedSeed(filter: seed.filter, initialItems: engine.items,
                                              anchorWorkID: current.id, nextCursor: engine.nextCursor,
                                              totalCount: engine.totalCount, allAccountsCount: seed.allAccountsCount)
    }

    private func close() {
        if !isRootTab { rememberPosition() }
        closeForNavigation()
    }

    private func closeForNavigation() {
        if isRootTab {
            saveCurrentSnapshot()
            engine.setUserPaused(true)
            return
        }
        exited = true
        // Pause immediately so dismissal animates smoothly without blanking or tearing down AVPlayerLayer mid-flight.
        engine.setUserPaused(true)
        if let onClose { onClose() }
        else { workspace.router.closeWorkPresentation() }
    }
}

#if os(macOS)
private struct FeedWheelMonitor: NSViewRepresentable {
    let enabled: Bool
    let excluded: CGRect?
    let step: (Int) -> Void

    func makeNSView(context: Context) -> MonitorView { MonitorView() }
    func updateNSView(_ view: MonitorView, context: Context) {
        view.enabled = enabled
        view.excluded = excluded
        view.step = step
    }

    static func dismantleNSView(_ view: MonitorView, coordinator: ()) {
        view.removeMonitor()
    }

    final class MonitorView: NSView {
        var enabled = true
        var excluded: CGRect?
        var step: ((Int) -> Void)?
        override var isFlipped: Bool { true }
        private var monitor: Any?
        private var distance: CGFloat = 0
        private var stepped = false
        private var lastTick: TimeInterval = 0
        private var lastPage: TimeInterval = 0

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            removeMonitor()
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                guard let self else { return event }
                return self.handle(event)
            }
        }

        func removeMonitor() {
            if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil }
        }

        private func handle(_ event: NSEvent) -> NSEvent? {
            let location = convert(event.locationInWindow, from: nil)
            guard enabled, event.window === window, superview != nil,
                  bounds.contains(location), excluded?.contains(location) != true,
                  abs(event.scrollingDeltaY) > abs(event.scrollingDeltaX),
                  !event.modifierFlags.contains(.control) else { return event }
            if !event.momentumPhase.isEmpty { return nil }
            if event.phase.contains(.began) || event.timestamp - lastTick > 0.22 {
                distance = 0
                stepped = false
            }
            lastTick = event.timestamp
            if !stepped {
                distance += event.scrollingDeltaY
                let threshold: CGFloat = event.hasPreciseScrollingDeltas ? 34 : 1
                if abs(distance) >= threshold, event.timestamp - lastPage > 0.28 {
                    stepped = true
                    lastPage = event.timestamp
                    step?(distance < 0 ? 1 : -1)
                }
            }
            return nil
        }
    }
}
#endif

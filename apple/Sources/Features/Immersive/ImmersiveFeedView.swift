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
    "chevron.down"
    #endif
}()

struct ImmersiveFeedView: View {
    let workspace: VaultWorkspace
    let seed: FeedSeed
    @AppStorage(ImmersivePreferences.mutedKey) private var muted = false
    @AppStorage(ImmersivePreferences.advanceKey) private var advance = false
    @State private var engine: ImmersiveFeedEngine?
    @State private var issue: String?
    @State private var revision = 0

    var body: some View {
        Group {
            if let engine {
                ImmersiveDeck(workspace: workspace, seed: seed, engine: engine, initiallyAdvances: advance)
            } else if let issue {
                VaultEmptyState(title: "无法打开沉浸式刷库", icon: "play.rectangle.on.rectangle", description: issue) {
                    Button("重试") { revision += 1 }
                    Button("返回") { workspace.router.closeWorkPresentation() }
                }
            } else {
                ProgressView("正在打开刷库…")
                    .overlay(alignment: .topLeading) {
                        stageButton("返回作品库", icon: immersiveCloseIcon, action: workspace.router.closeWorkPresentation)
                    }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black.ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        .task(id: revision) {
            issue = nil
            do {
                let result = try await workspace.session.makeFeed(seed: seed, initiallyMuted: muted)
                guard !Task.isCancelled else { result.teardown(); return }
                engine = result
            } catch {
                if !Task.isCancelled { issue = vaultErrorMessage(error) }
            }
        }
        .onDisappear { engine?.teardown(); engine = nil }
    }
}

private struct ImmersiveDeck: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var focused: Bool
    let workspace: VaultWorkspace
    let seed: FeedSeed
    let engine: ImmersiveFeedEngine
    @State private var position: RecordID?
    @State private var zoom: CGFloat = 1
    @State private var autoAdvance: Bool
    @State private var clearScreen = false
    @State private var showInspector = false
    @State private var tab: WorkInspectorTab = .overview
    @State private var rawExpanded = false
    @State private var rawVariant: RawVariant = .latest
    @State private var attempts: Set<RecordID> = []
    @State private var exited = false
    @State private var captionBounds: CGRect?

    init(workspace: VaultWorkspace, seed: FeedSeed, engine: ImmersiveFeedEngine, initiallyAdvances: Bool) {
        self.workspace = workspace
        self.seed = seed
        self.engine = engine
        _position = State(initialValue: seed.anchorWorkID)
        _autoAdvance = State(initialValue: initiallyAdvances)
    }

    private var current: WorkSummary { engine.items[engine.rawIndex] }
    private var settled: Bool { engine.rawIndex == engine.settledIndex }
    private var detail: WorkDetail? { engine.details[current.id] }
    private var slot: AVPlayerSlot? { settled ? engine.playerSlot(for: current.id) as? AVPlayerSlot : nil }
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
                    .sheet(isPresented: $showInspector) {
                        inspector
                            .presentationDetents([.fraction(0.55), .large])
                            .presentationDragIndicator(.visible)
                            .presentationBackgroundInteraction(.enabled(upThrough: .fraction(0.55)))
                    }
            } else {
                deck.inspector(isPresented: $showInspector) {
                    inspector.inspectorColumnWidth(min: 340, ideal: 400, max: 480)
                }
            }
        }
        .focusable().focused($focused).focusEffectDisabled()
        .task { focused = true }
        .onKeyPress(keys: [.upArrow, .downArrow, .leftArrow, .rightArrow, .space, .escape, "j", "k", "m", "l", "i", "f"]) {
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
            tab = .overview
        }
        .onChange(of: PlaybackKey(slot: slot.map(ObjectIdentifier.init), workID: current.id,
                                  assetID: detail?.mediaAssets.first(where: { $0.role == .videoPrimary })?.id,
                                  epoch: engine.authEpoch), initial: true) {
            wireAutoAdvance()
        }
        .onChange(of: phase) { _, phase in
            if phase == .background { engine.setBackgrounded(true) }
            if phase == .active { engine.setBackgrounded(false) }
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
            if !exited, workspace.router.feedSeed?.anchorWorkID == seed.anchorWorkID,
               workspace.session.authState == .authenticated { rememberPosition() }
            engine.teardown()
        }
        .accessibilityAction(named: "上一条作品") { _ = step(-1) }
        .accessibilityAction(named: "下一条作品") { _ = step(1) }
        .accessibilityAction(named: "播放或暂停") { togglePlayback() }
        .accessibilityAction(named: "静音或取消静音") { engine.setGlobalMuted(!engine.audio.globalMuted) }
        .accessibilityAction(named: "展开作品详情") { showInspector = true }
        .accessibilityAction(named: "切换清屏模式") { clearScreen.toggle() }
    }

    private var deck: some View {
        GeometryReader { geometry in
            ScrollViewReader { reader in
                ScrollView(.vertical) {
                    LazyVStack(spacing: 0) {
                        ForEach(engine.items) { work in
                            let active = work.id == current.id && settled
                            ImmersiveItemView(workspace: workspace, work: engine.details[work.id]?.summary ?? work,
                                              detail: active ? engine.details[work.id] : nil, active: active,
                                              failed: engine.failedDetails.contains(work.id),
                                              slide: active ? slideBinding : .constant(0), zoom: active ? $zoom : .constant(1),
                                              controls: active ? controls : .init(), showRaw: showRaw,
                                              tap: { if active { clearScreen.toggle() } },
                                              retry: { engine.invalidate(workID: work.id) })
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
                .onAppear { reader.scrollTo(position ?? seed.anchorWorkID, anchor: .center) }
            }
        }
        .background(Color.black.ignoresSafeArea())
        .overlay {
            ImmersiveOverlayView(workspace: workspace, engine: engine, seed: seed, work: detail?.summary ?? current,
                                 detail: detail, controls: controls, close: close, inspect: { showInspector = true },
                                 showRaw: showRaw, navigate: closeForNavigation, step: step,
                                 autoAdvance: $autoAdvance, clearScreen: $clearScreen,
                                 captionBounds: $captionBounds)
                .id(current.id)
        }
        #if os(macOS)
        .coordinateSpace(name: "immersiveDeck")
        .background {
            FeedWheelMonitor(enabled: zoom <= 1.05, excluded: captionBounds) { _ = step($0) }
        }
        #endif
        .overlay(alignment: .top) { ToastOverlay(router: workspace.router).padding(.top, 45) }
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
                WorkInspectorView(workspace: workspace, detail: detail, tab: $tab, rawExpanded: $rawExpanded,
                                  rawVariant: $rawVariant, onNavigate: closeForNavigation).id(detail.id)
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
              livePlaying: settled && engine.audio.liveIsPlaying, attempted: attempts,
              togglePlay: togglePlayback, toggleMute: { engine.setGlobalMuted(!engine.audio.globalMuted) },
              toggleMusic: {
                  if engine.isUserPaused { engine.setUserPaused(false) }
                  else { engine.setBGMPlaying(!engine.audio.bgmIsPlaying) }
              },
              setLive: { asset in
                  if asset != nil { zoom = 1; if engine.isUserPaused { engine.setUserPaused(false) } }
                  engine.setLiveActive(asset != nil)
              },
              attempt: { asset in
                  attempts.insert(asset.id)
                  engine.allowCodecOverride(asset.id)
              })
    }

    private var audible: Bool {
        guard phase == .active, settled, !engine.isUserPaused, !engine.audio.globalMuted else { return false }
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
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.24)) { position = engine.items[index].id }
        return true
    }

    private struct PlaybackKey: Equatable {
        let slot: ObjectIdentifier?
        let workID: RecordID
        let assetID: RecordID?
        let epoch: UInt64
    }

    private func wireAutoAdvance() {
        guard let slot, current.workType == .video else { return }
        let nextPosition = $position
        let autoAdvanceEnabled = $autoAdvance
        let motion = reduceMotion
        let feed = engine
        slot.advanceAtEnd = { [weak feed] in
            guard let feed, autoAdvanceEnabled.wrappedValue, feed.rawIndex == feed.settledIndex else { return false }
            let next = feed.rawIndex + 1
            guard feed.items.indices.contains(next) else { feed.loadNextPage(); return false }
            feed.select(index: next)
            withAnimation(motion ? nil : .easeInOut(duration: 0.24)) {
                nextPosition.wrappedValue = feed.items[next].id
            }
            return true
        }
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
        if current.workType == .video || engine.audio.liveIsPlaying { engine.setUserPaused(!engine.isUserPaused) }
        else { controls.toggleMusic() }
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
        case "i": showInspector.toggle()
        case "f":
            #if os(macOS)
            NSApp.keyWindow?.toggleFullScreen(nil)
            #else
            clearScreen.toggle()
            #endif
        case .escape:
            if showInspector { showInspector = false } else { close() }
        default: return .ignored
        }
        return .handled
    }

    private func showRaw(_ variant: RawVariant) {
        rawVariant = variant
        rawExpanded = true
        tab = .files
        showInspector = true
    }

    private func rememberPosition() {
        workspace.router.feedReturn = FeedSeed(filter: seed.filter, initialItems: engine.items,
                                              anchorWorkID: current.id, nextCursor: engine.nextCursor,
                                              totalCount: engine.totalCount, allAccountsCount: seed.allAccountsCount)
    }

    private func close() {
        rememberPosition()
        closeForNavigation()
    }

    private func closeForNavigation() {
        exited = true
        // Pause immediately so dismissal animates smoothly without blanking or tearing down AVPlayerLayer mid-flight.
        engine.setUserPaused(true)
        workspace.router.closeWorkPresentation()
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

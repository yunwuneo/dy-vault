import DyVaultCore
import SwiftUI
#if os(macOS)
import AppKit
#endif

struct WorkDetailView: View {
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.horizontalSizeClass) private var sizeClass
    @FocusState private var stageFocused: Bool
    let workspace: VaultWorkspace
    let seed: FeedSeed?
    @State private var selectedID: RecordID
    @State private var items: [WorkSummary]
    @State private var nextCursor: String?
    @State private var total: Int64
    @State private var usedCursors: Set<String> = []
    @State private var loadingNext = false
    @State private var detail: WorkDetail?
    @State private var issue: String?
    @State private var storageFailure = false
    @State private var playback: DetailPlayback?
    @State private var pictureInPicture = PlayerPictureInPicture()
    @State private var showInspector = false
    @State private var fullStage = false
    @State private var resumeInspector = false
    @State private var tab: WorkInspectorTab = .overview
    @State private var rawExpanded = false
    @State private var rawVariant: RawVariant = .latest
    @State private var slideIndex = 0
    @State private var zoom: CGFloat = 1
    @State private var refreshID = 0

    init(workspace: VaultWorkspace, workID: RecordID, seed: FeedSeed?) {
        self.workspace = workspace
        self.seed = seed
        _selectedID = State(initialValue: workID)
        _items = State(initialValue: seed?.initialItems ?? [])
        _nextCursor = State(initialValue: seed?.nextCursor)
        _total = State(initialValue: seed?.totalCount ?? 1)
    }

    private var router: VaultRouter { workspace.router }
    private var session: VaultSession { workspace.session }
    private var current: WorkDetail? { detail?.id == selectedID ? detail : nil }
    private var summary: WorkSummary? { current?.summary ?? items.first { $0.id == selectedID } }
    private var index: Int? { items.firstIndex { $0.id == selectedID } }
    private var mediaActive: Bool {
        !workspace.storageOffline && !storageFailure && (scenePhase == .active || pictureInPicture.keepsPlaybackActive)
    }
    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    var body: some View {
        Group {
            if compact {
                stage
                    .sheet(isPresented: $showInspector) {
                        inspector
                            .presentationDetents([.fraction(0.46), .large])
                            .presentationDragIndicator(.visible)
                            .presentationBackgroundInteraction(.enabled(upThrough: .fraction(0.46)))
                    }
            } else {
                stage.inspector(isPresented: $showInspector) {
                    inspector.inspectorColumnWidth(min: 340, ideal: 400, max: 480)
                }
            }
        }
        #if os(macOS)
        .frame(minWidth: 760, idealWidth: 1120, minHeight: 560, idealHeight: 760)
        #endif
        .focusable()
        .focused($stageFocused)
        .focusEffectDisabled()
        .onKeyPress(keys: [.space, "m", "f", .leftArrow, .rightArrow, .upArrow, .downArrow, .escape]) { press in
            handleKey(press)
        }
        .task {
            stageFocused = true
            do {
                let controller = try DetailPlayback(session: session)
                controller.onAdvanceSlide = { next in
                    slideIndex = next
                }
                playback = controller
            }
            catch { issue = vaultErrorMessage(error) }
        }
        .onChange(of: compact, initial: true) { _, compact in
            if !fullStage { showInspector = !compact }
        }
        .task(id: DetailLoad(id: selectedID, revision: refreshID, epoch: session.authEpoch, accountID: session.selectedAccountID)) { await fetch() }
        .task(id: loadingNext) {
            if loadingNext { await loadNextWorks() }
        }
        .task {
            let updates = await session.invalidations.updates()
            for await topics in updates {
                guard !Task.isCancelled else { return }
                if !topics.isDisjoint(with: [.work(selectedID), .resync, .library, .creators])
                    || (topics.contains(.accounts) && current?.mediaAssets.contains(where: { [.scheduled, .pausedAccount].contains($0.retryState) }) == true) {
                    refreshID += 1
                }
            }
        }
        .onChange(of: PlaybackScope(detail: current, epoch: session.authEpoch, active: mediaActive), initial: true) {
            syncPlayback()
        }
        .onChange(of: playback == nil) { syncPlayback() }
        .onChange(of: workspace.storageOffline) { wasOffline, isOffline in
            if wasOffline && !isOffline { refreshID += 1 }
            if isOffline { pictureInPicture.detach() }
        }
        .onDisappear { pictureInPicture.detach(); playback?.release() }
        #if os(iOS)
        .modifier(WorkAudioSessionModifier(audible: playback?.audible == true, pause: pauseAudio))
        #endif
    }

    private struct DetailLoad: Equatable { let id: RecordID; let revision: Int; let epoch: UInt64; let accountID: RecordID? }
    private struct PlaybackScope: Equatable { let detail: WorkDetail?; let epoch: UInt64; let active: Bool }

    private var manualSlideBinding: Binding<Int> {
        Binding(
            get: { slideIndex },
            set: { next in
                slideIndex = next
                playback?.selectSlide(next, manual: true)
            }
        )
    }

    private var stage: some View {
        MediaStageView(workspace: workspace, summary: summary, detail: current, active: mediaActive,
                       storageOffline: storageFailure, slideIndex: manualSlideBinding, zoom: $zoom, controls: stageControls, showRaw: showRaw,
                       tap: playback?.isLiveAlbum == true ? { playback?.setPlaying(!(playback?.playing ?? false)) } : nil)
            .id(selectedID)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.black.ignoresSafeArea())
            .overlay {
                if let issue {
                    VStack(spacing: 10) {
                        Text(issue).font(.subheadline)
                        Button("重新加载") { refreshID += 1 }.buttonStyle(.bordered)
                    }.modifier(StageFallbackCard(immersive: false))
                } else if current == nil && !workspace.storageOffline && !storageFailure {
                    ProgressView("正在载入作品…")
                        .padding(12).vaultGlass(in: .capsule, variant: .clear)
                }
            }
            .overlay(alignment: .top) { stageToolbar }
            .environment(\.colorScheme, .dark)
            .simultaneousGesture(
                DragGesture(minimumDistance: 32)
                    .onEnded { value in
                        guard compact, zoom <= 1.05, !showInspector,
                              value.translation.height > 90,
                              value.translation.height > abs(value.translation.width) * 1.4 else { return }
                        closeDetail()
                    }
            )
    }

    private var primaryExportAsset: AssetView? {
        guard let current else { return nil }
        if current.summary.workType == .video {
            return current.mediaAssets.first { $0.role == .videoPrimary && $0.status == .ready }
        }
        let slides = LiveAlbumMatcher.build(from: current.mediaAssets).slides
        if slides.indices.contains(slideIndex), slides[slideIndex].image.status == .ready {
            return slides[slideIndex].image
        }
        return nil
    }

    private var stageToolbar: some View {
        VaultGlassGroup(spacing: 8) {
            HStack(spacing: 8) {
                stageButton("关闭作品详情", icon: "xmark", action: closeDetail)
                if compact {
                    Spacer(minLength: 4)
                    if let index, max(total, Int64(items.count)) > 1 {
                        Text("\(index + 1) / \(max(total, Int64(items.count)))")
                            .vaultNumber(.caption.weight(.semibold))
                            .foregroundStyle(.white.opacity(0.9))
                            .padding(.horizontal, 10)
                            .frame(minHeight: 34)
                            .vaultGlass(in: .capsule, variant: .clear)
                    }
                    Spacer(minLength: 4)
                    stageButton("作品详情", icon: "info.circle") { showInspector.toggle() }
                    compactOverflowMenu
                } else {
                    if !fullStage, let index {
                        stageButton("上一条作品", icon: "chevron.up") { moveWork(-1) }
                            .disabled(index == 0)
                        Text("\(index + 1) / \(max(total, Int64(items.count)))").vaultNumber(.caption)
                            .padding(.horizontal, 9).vaultHitTarget().vaultGlass(in: .capsule, variant: .clear)
                        stageButton("下一条作品", icon: "chevron.down") { moveWork(1) }
                            .disabled(loadingNext || (index + 1 >= items.count && nextCursor == nil))
                    }
                    Spacer(minLength: 1)
                    if fullStage {
                        stageButton("退出全屏", icon: "arrow.down.right.and.arrow.up.left", action: toggleFullScreen)
                    } else {
                        stageButton("沉浸式刷库", icon: "play.rectangle.on.rectangle", action: openFeed)
                            .disabled(summary == nil)
                        Button {
                            showInspector.toggle()
                        } label: {
                            Label("详情", systemImage: "sidebar.trailing")
                                .padding(.horizontal, 8).vaultHitTarget()
                        }
                        .buttonStyle(.plain)
                        .vaultGlass(in: .capsule, variant: .clear, interactive: true)
                        .keyboardShortcut("i", modifiers: [.command, .option])
                    }
                }
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 8)
        .background { VaultColors.overlayScrimTop.ignoresSafeArea(edges: .top).allowsHitTesting(false) }
    }

    private var compactOverflowMenu: some View {
        Menu {
            if summary != nil {
                Button("沉浸式刷库", systemImage: "play.rectangle.on.rectangle", action: openFeed)
            }
            if let index {
                Section {
                    Button("上一条作品", systemImage: "chevron.up") { moveWork(-1) }
                        .disabled(index == 0)
                    Button("下一条作品", systemImage: "chevron.down") { moveWork(1) }
                        .disabled(loadingNext || (index + 1 >= items.count && nextCursor == nil))
                }
            }
            Section {
                if pictureInPicture.active || pictureInPicture.possible {
                    Button(pictureInPicture.active ? "退出画中画" : "画中画",
                           systemImage: pictureInPicture.active ? "pip.exit" : "pip.enter") {
                        pictureInPicture.toggle()
                    }
                }
                if let link = summary?.trustedShareURL {
                    Link(destination: link) { Label("在抖音打开", systemImage: "safari") }
                }
                if let awemeID = summary?.awemeID {
                    Button("复制作品 ID", systemImage: "document.on.document") {
                        copyWorkText(awemeID)
                        workspace.router.notify("已复制作品 ID")
                    }
                }
            }
        } label: {
            Image(systemName: "ellipsis")
                .font(.body.weight(.semibold))
                .foregroundStyle(.white)
                .vaultHitTarget()
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .vaultGlass(in: .circle, variant: .clear, interactive: true)
        .accessibilityLabel("更多操作")
    }

    private func closeDetail() {
        // Pause immediately without tearing down AVPlayerLayer mid-transition; onDisappear releases cleanly.
        pauseAudio()
        router.closeWorkPresentation()
    }

    private var inspector: some View {
        VStack(spacing: 0) {
            HStack {
                Text("作品详情").font(.headline)
                Spacer()
                if let link = summary?.trustedShareURL {
                    Link(destination: link) { Label("在抖音打开", systemImage: "safari").labelStyle(.iconOnly).vaultHitTarget() }
                }
                Button("收起检视栏", systemImage: "xmark") { showInspector = false }
                    .labelStyle(.iconOnly).buttonStyle(.plain).vaultHitTarget()
            }.padding(.horizontal, 12).padding(.top, 6)
            if let current {
                WorkInspectorView(
                    workspace: workspace,
                    detail: current,
                    tab: $tab,
                    rawExpanded: $rawExpanded,
                    rawVariant: $rawVariant,
                    onInteractionUpdated: { result in
                        let accountID = session.selectedAccountID
                        if detail?.id == result.workID {
                            detail = detail?.applying(result, accountID: accountID)
                        }
                        if let idx = items.firstIndex(where: { $0.id == result.workID }) {
                            items[idx] = items[idx].applying(result, accountID: accountID)
                        }
                    },
                    onNavigate: router.closeWorkPresentation
                )
                    .id(current.id)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    if let summary { Text(summary.displayAuthor); Text(summary.displayTitle).font(.subheadline).lineLimit(3) }
                    if let issue { VaultNotice(issue) }
                    else { SkeletonBlock(height: 72) }
                    Spacer()
                }.padding(12)
            }
        }
        .background(VaultColors.surface)
    }

    private var stageControls: MediaStageControls {
        guard let playback else { return .init(fullScreen: toggleFullScreen) }
        return .init(video: playback.video, bgm: playback.bgm, muted: playback.audio.globalMuted,
                     playing: playback.playing, musicPlaying: playback.audio.bgmIsPlaying && playback.playing,
                     livePlaying: playback.audio.liveIsPlaying,
                     isLiveAlbum: playback.isLiveAlbum, slideLocked: playback.isSlideLocked,
                     slideProgress: playback.slideDwellProgress,
                     attempted: playback.attempted, pictureInPicture: pictureInPicture,
                     togglePlay: { playback.setPlaying(!playback.playing) },
                     toggleMute: { playback.setMuted(!playback.audio.globalMuted) },
                     toggleMusic: {
                         if !playback.playing { playback.setPlaying(true) }
                         playback.setBGMPlaying(!playback.audio.bgmIsPlaying)
                     },
                     setLive: { playback.setLive($0) },
                     lockSlide: { playback.lockSlide() },
                     resumeAutoSlide: { playback.resumeAutoSlide() },
                     attempt: { playback.tryPlayback($0) }, fullScreen: toggleFullScreen)
    }

    private func fetch() async {
        let id = selectedID
        issue = nil
        do {
            let data = try await session.api.work(id, accountID: session.selectedAccountID)
            guard !Task.isCancelled, selectedID == id else { return }
            detail = data
            storageFailure = false
        } catch {
            guard !Task.isCancelled, selectedID == id else { return }
            storageFailure = (error as? DyVaultError)?.isStorageOffline == true
            if !storageFailure { issue = vaultErrorMessage(error) }
        }
    }

    private func syncPlayback() {
        playback?.update(work: current, epoch: session.authEpoch, active: mediaActive)
    }

    private func pauseAudio() {
        playback?.setPlaying(false)
        playback?.setLive(nil)
        playback?.setBGMPlaying(false)
    }

    private func moveWork(_ direction: Int) {
        guard let index else { return }
        guard items.indices.contains(index + direction) else {
            if direction > 0 && nextCursor != nil { loadingNext = true }
            return
        }
        selectWork(items[index + direction].id)
    }

    private func selectWork(_ id: RecordID) {
        pictureInPicture.detach()
        playback?.release()
        selectedID = id
        storageFailure = false
        slideIndex = 0
        zoom = 1
        rawExpanded = false
        rawVariant = .latest
        tab = .overview
        stageFocused = true
    }

    private func loadNextWorks() async {
        defer { loadingNext = false }
        guard let seed, let cursor = nextCursor, !usedCursors.contains(cursor) else { return }
        let anchor = selectedID
        do {
            let query = try seed.filter.validatedQuery(pagination: .cursor(cursor), allAccountsCount: seed.allAccountsCount)
            let result = try await session.api.works(query)
            try Task.checkCancellation()
            usedCursors.insert(cursor)
            var seen = Set(items.map(\.id))
            let appended = result.items.filter { seen.insert($0.id).inserted }
            items.append(contentsOf: appended)
            total = result.total
            nextCursor = result.nextCursor.flatMap { usedCursors.contains($0) ? nil : $0 }
            if selectedID == anchor, let next = appended.first { selectWork(next.id) }
        } catch {
            if !Task.isCancelled { router.notify(vaultErrorMessage(error), tone: .danger) }
        }
    }

    private func moveSlide(_ direction: Int) {
        guard let current else { return }
        let album = LiveAlbumMatcher.build(from: current.mediaAssets)
        if album.slides.indices.contains(slideIndex + direction) {
            let next = slideIndex + direction
            slideIndex = next
            playback?.selectSlide(next, manual: true)
        }
    }

    private func toggleFullScreen() {
        if fullStage { showInspector = resumeInspector }
        else { resumeInspector = showInspector; showInspector = false }
        fullStage.toggle()
        #if os(macOS)
        if let window = NSApp.keyWindow, !window.isSheet, window.styleMask.contains(.fullScreen) != fullStage {
            window.toggleFullScreen(nil)
        }
        #endif
    }

    private func showRaw(_ variant: RawVariant) {
        rawVariant = variant
        rawExpanded = true
        tab = .files
        showInspector = true
    }

    private func openFeed() {
        guard let summary else { return }
        let items = items.isEmpty ? [summary] : items
        router.showFeed(.init(filter: seed?.filter ?? WorksFilter(), initialItems: items,
                              anchorWorkID: selectedID, nextCursor: nextCursor,
                              totalCount: total, allAccountsCount: seed?.allAccountsCount ?? workspace.accounts.count))
    }

    private func handleKey(_ press: KeyPress) -> KeyPress.Result {
        guard press.modifiers.isDisjoint(with: [.command, .control, .option]) else { return .ignored }
        switch press.key {
        case .space:
            if summary?.workType == .video || playback?.isLiveAlbum == true { stageControls.togglePlay() }
            else { stageControls.toggleMusic() }
        case "m": stageControls.toggleMute()
        case "f": toggleFullScreen()
        case .leftArrow: moveSlide(-1)
        case .rightArrow: moveSlide(1)
        case .upArrow: moveWork(-1)
        case .downArrow: moveWork(1)
        case .escape:
            if fullStage { toggleFullScreen() }
            else { router.closeWorkPresentation() }
        default: return .ignored
        }
        return .handled
    }
}

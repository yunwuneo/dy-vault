import DyVaultCore
import SwiftUI

struct ImmersiveOverlayView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let engine: ImmersiveFeedEngine
    let seed: FeedSeed
    let work: WorkSummary
    let detail: WorkDetail?
    let controls: MediaStageControls
    let isRootTab: Bool
    var rootSource: Binding<RootFeedSource>?
    var rootOrder: RootFeedOrder? = nil
    var onToggleRootOrder: (() -> Void)? = nil
    var onReshuffleRootFeed: (() -> Void)? = nil
    let contextTitle: String?
    var hasStaleUpdate = false
    var onRefreshRootFeed: (() -> Void)? = nil
    let close: () -> Void
    let openDetailSheet: () -> Void
    let openActionsSheet: () -> Void
    let openAuthorProfile: () -> Void
    var interactionPending = false
    var onToggleLike: (() -> Void)? = nil
    var onToggleBookmark: (() -> Void)? = nil
    let step: (Int) -> Bool
    @Binding var clearScreen: Bool
    @Binding var captionBounds: CGRect?
    @Binding var autoAdvance: Bool
    @Binding var smartFill: Bool
    @Binding var playbackRate: Double
    @State private var fullCaption = false
    @State private var captionTruncated = false
    @State private var showDesktopMore = false
    @Namespace private var sourceIndicatorNS

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var album: AlbumPresentation? { detail.map { LiveAlbumMatcher.build(from: $0.mediaAssets) } }
    private var slide: AlbumSlideItem? {
        guard let album, album.slides.indices.contains(engine.slideIndex) else { return nil }
        return album.slides[engine.slideIndex]
    }
    private var live: AssetView? { work.workType == .liveAlbum ? slide?.liveVideo : nil }
    private var isVideo: Bool { work.workType == .video }
    private var exportAsset: AssetView? {
        if isVideo {
            return detail?.mediaAssets.first { $0.role == .videoPrimary && $0.status == .ready }
        }
        return slide?.image.status == .ready ? slide?.image : nil
    }
    private var hasCaptionText: Bool {
        !work.descText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    private var showsPausedIndicator: Bool {
        isVideo && engine.rawIndex == engine.settledIndex && engine.isUserPaused && controls.video?.failure == nil
    }

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                if showsPausedIndicator {
                    Image(systemName: "play.fill")
                        .font(.system(size: 44, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.76))
                        .shadow(color: .black.opacity(0.55), radius: 12, y: 2)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }

                VStack(spacing: 0) {
                    if !clearScreen {
                        topBar
                    }
                    Spacer(minLength: 4)
                    if !clearScreen {
                        HStack(alignment: .bottom, spacing: 12) {
                            caption(maxHeight: geometry.size.height * 0.28)
                                .frame(maxWidth: min(geometry.size.width - 84, 520), alignment: .leading)
                            Spacer(minLength: 0)
                            actionRail
                        }
                        .padding(.horizontal, 14)
                        .padding(.bottom, 6)

                        progressStrip
                            .padding(.horizontal, 14)
                    }
                }
                .padding(.bottom, clearScreen ? 0 : 8)
                .overlay(alignment: .bottom) {
                    if clearScreen {
                        passiveProgressStrip
                            .padding(.horizontal, 14)
                            .padding(.bottom, 4)
                    }
                }
                .background(alignment: .top) {
                    if !clearScreen {
                        VaultColors.overlayScrimTop
                            .frame(height: 110)
                            .ignoresSafeArea(edges: .top)
                            .allowsHitTesting(false)
                    }
                }
                .background(alignment: .bottom) {
                    if !clearScreen {
                        VaultColors.overlayScrimBottom
                            .frame(height: min(geometry.size.height * 0.42, 340))
                            .ignoresSafeArea(edges: .bottom)
                            .allowsHitTesting(false)
                    }
                }
            }
        }
    }

    private var topBar: some View {
        HStack(spacing: 12) {
            if isRootTab, let rootSource {
                ZStack {
                    HStack(spacing: 22) {
                        ForEach(RootFeedSource.allCases) { source in
                            let selected = rootSource.wrappedValue == source
                            Button {
                                if selected && rootOrder == .random, let onReshuffleRootFeed {
                                    onReshuffleRootFeed()
                                } else if selected && hasStaleUpdate {
                                    onRefreshRootFeed?()
                                } else if rootSource.wrappedValue != source {
                                    withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                                        rootSource.wrappedValue = source
                                    }
                                }
                            } label: {
                                VStack(spacing: 4) {
                                    HStack(alignment: .top, spacing: 3) {
                                        Text(source.rawValue)
                                            .font(.system(size: 16, weight: selected ? .semibold : .regular))
                                            .foregroundStyle(selected ? .white : .white.opacity(0.62))
                                            .shadow(color: .black.opacity(0.45), radius: 4, y: 1)
                                        if selected && hasStaleUpdate {
                                            Circle()
                                                .fill(Color.white)
                                                .frame(width: 5, height: 5)
                                                .shadow(color: .black.opacity(0.4), radius: 2)
                                                .offset(y: 2)
                                        }
                                    }
                                    if selected {
                                        Capsule()
                                            .fill(.white)
                                            .frame(width: 22, height: 2)
                                            .shadow(color: .black.opacity(0.35), radius: 2, y: 1)
                                            .matchedGeometryEffect(id: "rootFeedSourceUnderline", in: sourceIndicatorNS)
                                    } else {
                                        Color.clear.frame(width: 22, height: 2)
                                    }
                                }
                                .frame(minHeight: 36)
                                .contentShape(.rect)
                            }
                            .buttonStyle(.plain)
                            .accessibilityAddTraits(selected ? [.isSelected] : [])
                            .accessibilityHint(selected && hasStaleUpdate ? "有新归档作品，点击刷新" : "")
                        }
                    }

                    HStack {
                        if rootOrder == .random, let onReshuffleRootFeed {
                            Button(action: onReshuffleRootFeed) {
                                Image(systemName: "arrow.clockwise")
                                    .font(.system(size: 16, weight: .medium))
                                    .foregroundStyle(.white.opacity(0.82))
                                    .shadow(color: .black.opacity(0.45), radius: 4, y: 1)
                                    .frame(width: 40, height: 36)
                                    .contentShape(.rect)
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("换一批随机")
                        }
                        Spacer(minLength: 0)
                        if let rootOrder, let onToggleRootOrder {
                            Button(action: onToggleRootOrder) {
                                HStack(spacing: 4) {
                                    Image(systemName: rootOrder.icon)
                                        .font(.system(size: 13, weight: .semibold))
                                    Text(rootOrder.title)
                                        .font(.system(size: 13, weight: rootOrder == .random ? .semibold : .medium))
                                }
                                .foregroundStyle(rootOrder == .random ? .white : .white.opacity(0.76))
                                .shadow(color: .black.opacity(0.45), radius: 4, y: 1)
                                .frame(minHeight: 36)
                                .padding(.horizontal, 4)
                                .contentShape(.rect)
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(rootOrder == .random ? "当前随机推荐，点击切换为最新" : "当前最近发现，点击切换为随机")
                        }
                    }
                }
            } else {
                Button(action: close) {
                    Image(systemName: immersiveCloseIcon)
                        .font(.system(size: 19, weight: .semibold))
                        .foregroundStyle(.white)
                        .shadow(color: .black.opacity(0.55), radius: 4, y: 1)
                        .frame(width: 40, height: 40)
                        .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("返回")

                Spacer(minLength: 0)

                if let contextTitle, !contextTitle.isEmpty {
                    Text(contextTitle)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(.white.opacity(0.84))
                        .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
                        .lineLimit(1)
                }

                Spacer(minLength: 0)

                #if os(macOS)
                HStack(spacing: 4) {
                    Button { _ = step(-1) } label: {
                        Image(systemName: "chevron.up")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(.white.opacity(engine.rawIndex == 0 ? 0.3 : 0.88))
                            .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
                            .frame(width: 30, height: 30)
                    }
                    .buttonStyle(.plain)
                    .disabled(engine.rawIndex == 0)
                    .accessibilityLabel("上一条")

                    Button { _ = step(1) } label: {
                        Image(systemName: "chevron.down")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(.white.opacity(engine.rawIndex + 1 >= engine.items.count && engine.nextCursor == nil ? 0.3 : 0.88))
                            .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
                            .frame(width: 30, height: 30)
                    }
                    .buttonStyle(.plain)
                    .disabled(engine.rawIndex + 1 >= engine.items.count && engine.nextCursor == nil)
                    .accessibilityLabel("下一条")
                }
                #else
                Color.clear.frame(width: 40, height: 40)
                #endif
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 6)
    }

    private var interaction: ResolvedWorkInteraction {
        work.resolvedInteraction(accountID: workspace.session.selectedAccountID, detail: detail)
    }

    private var actionRail: some View {
        VStack(spacing: 14) {
            // 1. Author Avatar (44x44 + 1.5pt white border)
            Button(action: openAuthorProfile) {
                WorkAvatarView(session: workspace.session, work: work, size: 44)
                    .overlay(Circle().strokeBorder(.white.opacity(0.92), lineWidth: 1.5))
                    .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("作者 \(work.displayAuthor)")

            // 2. Like
            if let onToggleLike {
                let liked = interaction.liked
                let likeLabel = interaction.diggCount.map(VaultFormat.compactCount) ?? "赞"
                interactionRailButton(
                    icon: liked ? "heart.fill" : "heart",
                    label: likeLabel,
                    active: liked,
                    activeColor: VaultColors.likeActive,
                    accessibilityTitle: liked ? "取消点赞，当前 \(likeLabel)" : "点赞，当前 \(likeLabel)",
                    action: onToggleLike
                )
            }

            // 3. Bookmark
            if let onToggleBookmark {
                let bookmarked = interaction.bookmarked
                let bookmarkLabel = interaction.collectCount.map(VaultFormat.compactCount) ?? "收藏"
                interactionRailButton(
                    icon: bookmarked ? "star.fill" : "star",
                    label: bookmarkLabel,
                    active: bookmarked,
                    activeColor: VaultColors.bookmarkActive,
                    accessibilityTitle: bookmarked ? "取消收藏，当前 \(bookmarkLabel)" : "收藏，当前 \(bookmarkLabel)",
                    action: onToggleBookmark
                )
            }

            // 4. Single dynamic audio / LIVE slot
            if isVideo {
                railButton(
                    icon: controls.muted ? "speaker.slash" : "speaker.wave.2",
                    label: controls.muted ? "静音" : "声音",
                    accessibilityTitle: controls.muted ? "取消静音" : "静音",
                    action: controls.toggleMute
                )
            } else if let live, live.status == .ready {
                if !CodecCompatibility.check(codec: live.videoCodec, isH265: live.isH265).canPlay || controls.video?.failure != nil {
                    OriginalFileExporter(
                        session: workspace.session,
                        asset: live,
                        awemeID: work.awemeID,
                        title: "导出实况",
                        iconOnly: true
                    )
                    .font(.system(size: 24, weight: .regular))
                    .foregroundStyle(.white)
                    .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
                    .buttonStyle(.plain)
                } else {
                    railButton(
                        icon: "livephoto",
                        label: controls.livePlaying ? "播放中" : "实况",
                        accessibilityTitle: controls.livePlaying ? "停止锁播实况" : "锁播实况 LIVE",
                        highlighted: controls.livePlaying
                    ) {
                        controls.setLive(controls.livePlaying ? nil : live)
                    }
                }
            } else if album?.bgm != nil {
                railButton(
                    icon: controls.musicPlaying ? "music.note" : "music.note.slash",
                    label: controls.musicPlaying ? "音乐" : "已停",
                    accessibilityTitle: controls.musicPlaying ? "暂停背景音乐" : "播放背景音乐",
                    action: controls.toggleMusic
                )
            }

            // 5. Info
            railButton(
                icon: "info.circle",
                label: "详情",
                accessibilityTitle: "作品详情",
                action: openDetailSheet
            )

            // 6. More (bottom sheet on compact, popover on iPad / macOS)
            if compact {
                railButton(
                    icon: "ellipsis",
                    label: "更多",
                    accessibilityTitle: "更多播放与作品操作",
                    action: openActionsSheet
                )
            } else {
                railButton(
                    icon: "ellipsis",
                    label: "更多",
                    accessibilityTitle: "更多播放与作品操作",
                    action: { showDesktopMore.toggle() }
                )
                .popover(isPresented: $showDesktopMore, arrowEdge: .leading) {
                    ImmersiveDesktopActionsPopover(
                        workspace: workspace,
                        work: work,
                        controls: controls,
                        album: album,
                        exportAsset: exportAsset,
                        autoAdvance: $autoAdvance,
                        smartFill: $smartFill,
                        clearScreen: $clearScreen,
                        playbackRate: $playbackRate,
                        closePopover: { showDesktopMore = false }
                    )
                    .presentationCompactAdaptation(.popover)
                }
            }
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    private func interactionRailButton(
        icon: String,
        label: String,
        active: Bool,
        activeColor: Color,
        accessibilityTitle: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            VStack(spacing: 3) {
                Image(systemName: icon)
                    .font(.system(size: 27, weight: .regular))
                    .foregroundStyle(active ? activeColor : .white)
                    .symbolEffect(.bounce, value: active)
                    .frame(width: 44, height: 32)
                Text(label)
                    .vaultNumber(.system(size: 11, weight: .medium))
                    .foregroundStyle(.white.opacity(0.92))
                    .lineLimit(1)
            }
            .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
            .opacity(interactionPending ? 0.65 : 1)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .disabled(interactionPending)
        .accessibilityLabel(accessibilityTitle)
        .accessibilityAddTraits(active ? [.isSelected] : [])
        #if os(iOS)
        .sensoryFeedback(.impact(flexibility: .soft), trigger: active)
        #endif
    }

    private func railButton(
        icon: String,
        label: String,
        accessibilityTitle: String,
        highlighted: Bool = false,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            VStack(spacing: 3) {
                Image(systemName: icon)
                    .font(.system(size: 26, weight: .regular))
                    .foregroundStyle(highlighted ? VaultColors.preservedDot : .white)
                    .frame(width: 44, height: 32)
                Text(label)
                    .vaultNumber(.system(size: 11, weight: .medium))
                    .foregroundStyle(.white.opacity(0.92))
                    .lineLimit(1)
            }
            .shadow(color: .black.opacity(0.5), radius: 4, y: 1)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityTitle)
    }

    private func caption(maxHeight: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Button(action: openAuthorProfile) {
                Text("@\(work.displayAuthor)")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                    .shadow(color: .black.opacity(0.55), radius: 4, y: 1)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("查看作者 \(work.displayAuthor)")

            if hasCaptionText {
                if fullCaption {
                    ScrollView {
                        Text(work.descText)
                            .font(.system(size: 14, weight: .regular))
                            .foregroundStyle(.white.opacity(0.92))
                            .shadow(color: .black.opacity(0.5), radius: 3, y: 1)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .textSelection(.enabled)
                    }
                    .frame(maxHeight: maxHeight)
                    #if os(macOS)
                    .onGeometryChange(for: CGRect.self) { $0.frame(in: .named("immersiveDeck")) } action: { captionBounds = $0 }
                    .onDisappear { captionBounds = nil }
                    #endif
                    Button("收起") {
                        withAnimation(reduceMotion ? nil : VaultMotion.snap) { fullCaption = false }
                    }
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.85))
                    .shadow(color: .black.opacity(0.5), radius: 3, y: 1)
                    .buttonStyle(.plain)
                } else {
                    HStack(alignment: .bottom, spacing: 6) {
                        Text(work.descText)
                            .font(.system(size: 14, weight: .regular))
                            .foregroundStyle(.white.opacity(0.92))
                            .lineLimit(2)
                            .shadow(color: .black.opacity(0.5), radius: 3, y: 1)
                            .background {
                                GeometryReader { visibleProxy in
                                    Text(work.descText)
                                        .font(.system(size: 14, weight: .regular))
                                        .fixedSize(horizontal: false, vertical: true)
                                        .frame(width: visibleProxy.size.width, alignment: .leading)
                                        .hidden()
                                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { fullHeight in
                                            captionTruncated = fullHeight > visibleProxy.size.height + 2
                                        }
                                }
                            }

                        if captionTruncated {
                            Button("展开") {
                                withAnimation(reduceMotion ? nil : VaultMotion.snap) { fullCaption = true }
                            }
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.88))
                            .shadow(color: .black.opacity(0.5), radius: 3, y: 1)
                            .buttonStyle(.plain)
                            .fixedSize()
                        }
                    }
                }
            }

            if let error = engine.loadError {
                Button("重试加载更多", systemImage: "arrow.clockwise") {
                    engine.loadNextPage()
                }
                .font(.caption.weight(.medium))
                .foregroundStyle(.white.opacity(0.85))
                .buttonStyle(.plain)
                .help(vaultErrorMessage(error))
            } else if engine.isLoadingMore && engine.rawIndex >= engine.items.count - 1 {
                ProgressView("正在加载更多…")
                    .controlSize(.small)
                    .tint(.white)
                    .font(.caption)
                    .foregroundStyle(.white.opacity(0.8))
            }
        }
        .padding(.bottom, 4)
    }

    @ViewBuilder private var progressStrip: some View {
        if let player = controls.video?.player, isVideo, controls.video?.failure == nil {
            PlayerSeekBar(player: player, immersive: true)
        } else if let album, album.slides.count > 1 {
            albumSegments(album)
        }
    }

    @ViewBuilder private var passiveProgressStrip: some View {
        if let player = controls.video?.player, isVideo, controls.video?.failure == nil {
            PlayerSeekBar(player: player, passive: true)
        } else if let album, album.slides.count > 1 {
            albumSegments(album)
        }
    }

    private func albumSegments(_ album: AlbumPresentation) -> some View {
        HStack(spacing: 3) {
            ForEach(album.slides.indices, id: \.self) { index in
                Capsule()
                    .fill(index == engine.slideIndex ? Color.white : Color.white.opacity(0.28))
                    .frame(height: 2)
            }
        }
        .frame(height: 12)
        .allowsHitTesting(false)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("第 \(engine.slideIndex + 1) 张，共 \(album.slides.count) 张")
    }
}

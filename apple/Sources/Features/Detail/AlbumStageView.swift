import DyVaultCore
import SwiftUI

struct AlbumStageView: View {
    let workspace: VaultWorkspace
    let work: WorkSummary
    let album: AlbumPresentation
    let song: String
    let immersive: Bool
    let active: Bool
    @Binding var index: Int
    @Binding var zoom: CGFloat
    let controls: MediaStageControls
    let tap: (() -> Void)?
    var onSwipePastEnd: (() -> Void)? = nil
    @GestureState private var magnification: CGFloat = 1
    @GestureState private var dragging: CGSize = .zero
    @State private var pan: CGSize = .zero
    @State private var momentaryLive = false

    private var slide: AlbumSlideItem {
        album.slides[min(max(0, index), album.slides.count - 1)]
    }
    private var live: AssetView? { slide.liveVideo }
    private var scale: CGFloat { min(4, max(1, zoom * magnification)) }

    var body: some View {
        VStack(spacing: 0) {
            photo
            if !immersive {
                if let asset = album.bgm {
                    musicBar(asset)
                }
                if album.slides.count > 1 { thumbnails }
            }
        }
        .onChange(of: slide.id) { resetSlide() }
        .onChange(of: active) { if !active { resetSlide() } }
        .onChange(of: scale > 1.05) { _, enlarged in
            if enlarged {
                controls.lockSlide()
            } else {
                pan = .zero
            }
        }
        .onChange(of: controls.livePlaying) { _, playing in
            if playing { zoom = 1; pan = .zero }
        }
        #if os(macOS)
        .onKeyPress(keys: ["+", "=", "-", "0"]) { press in
            guard press.modifiers.contains(.command), !controls.livePlaying else { return .ignored }
            zoom = switch press.key {
            case "0": 1
            case "-": max(1, zoom - 0.5)
            default: min(4, zoom + 0.5)
            }
            return .handled
        }
        #endif
    }

    private var photo: some View {
        GeometryReader { geometry in
            let size = geometry.size
            ZStack {
                Color.black
                if active, controls.livePlaying, let live, let video = controls.video, video.failure == nil {
                    AuthenticatedVideoPlayer(slot: video) { slideImage }
                        .id(live.id)
                } else {
                    slideImage
                        .scaleEffect(scale)
                        .offset(clampedPan(size))
                }
                if !immersive { pageArrows }
            }
            .clipped()
            .contentShape(.rect)
            .gesture(MagnifyGesture()
                .updating($magnification) { value, state, _ in
                    if !controls.livePlaying { state = value.magnification }
                }
                .onEnded { value in
                    if !controls.livePlaying {
                        let next = min(4, max(1, zoom * value.magnification))
                        if next > 1.05 { controls.lockSlide() }
                        zoom = next
                    }
                })
            .simultaneousGesture(DragGesture(minimumDistance: 14)
                .updating($dragging) { value, state, _ in
                    if zoom > 1.05 { state = value.translation }
                }
                .onEnded { value in
                    if zoom > 1.05 { pan = limitPan(pan + value.translation, in: size) }
                    else if immersive && value.startLocation.x < 28 && value.translation.width > 0 {
                        // Reserve left-edge right swipe for popping the pushed feed cleanly.
                        return
                    }
                    else if abs(value.translation.width) > max(48, abs(value.translation.height) * 1.6) {
                        if value.translation.width < 0 && index >= max(0, album.slides.count - 1) {
                            onSwipePastEnd?()
                        } else {
                            step(value.translation.width > 0 ? -1 : 1)
                        }
                    }
                })
            .onTapGesture(count: 2) {
                guard !controls.livePlaying else { return }
                let next: CGFloat = zoom > 1.05 ? 1 : 2
                if next > 1.05 { controls.lockSlide() }
                zoom = next
                pan = .zero
            }
            .onTapGesture { tap?() }
            .onLongPressGesture(minimumDuration: 0.25, maximumDistance: 12) {
                guard !controls.livePlaying, zoom <= 1.05, let live, canPlay(live) else { return }
                momentaryLive = true
                controls.setLive(live)
            } onPressingChanged: { pressing in
                if !pressing, momentaryLive {
                    momentaryLive = false
                    controls.setLive(nil)
                }
            }
            .overlay(alignment: .topTrailing) {
                if !immersive {
                    VaultGlassGroup(spacing: 8) {
                        HStack(spacing: 8) {
                            if controls.isLiveAlbum && album.slides.count > 1 {
                                let autoRunning = !controls.slideLocked && controls.playing
                                Button {
                                    if autoRunning { controls.lockSlide() }
                                    else { zoom = 1; pan = .zero; controls.resumeAutoSlide() }
                                } label: {
                                    Label(autoRunning ? "自动连播" : "已停在当前页",
                                          systemImage: autoRunning ? "pause.fill" : "play.fill")
                                        .font(.caption.weight(.semibold))
                                        .padding(.horizontal, 9)
                                        .vaultHitTarget()
                                }
                                .buttonStyle(.plain)
                                .vaultGlass(in: .capsule, variant: .clear,
                                            tint: autoRunning ? VaultColors.accent.opacity(0.35) : nil,
                                            interactive: true)
                            }
                            if let live { liveControl(live) }
                            stageButton(zoom > 1.05 ? "还原缩放" : "放大", icon: zoom > 1.05 ? "minus.magnifyingglass" : "plus.magnifyingglass") {
                                if zoom <= 1.05 {
                                    controls.lockSlide()
                                    zoom = 2
                                } else {
                                    zoom = 1
                                }
                                pan = .zero
                            }
                        }
                    }
                    .padding(12)
                    .padding(.top, 48)
                    .background { VaultColors.overlayScrimTop.allowsHitTesting(false) }
                }
            }
            .overlay(alignment: .bottom) {
                if !immersive && controls.isLiveAlbum && album.slides.count > 1 {
                    AlbumSegmentedProgressBar(
                        slideCount: album.slides.count,
                        currentIndex: index,
                        isLiveAlbum: controls.isLiveAlbum,
                        slideLocked: controls.slideLocked,
                        livePlaying: controls.livePlaying && controls.playing,
                        dwellProgress: controls.slideProgress,
                        videoPlayer: controls.video?.player,
                        passive: false,
                        onSelect: { selected in index = selected }
                    )
                    .padding(.horizontal, 12)
                    .padding(.bottom, 6)
                }
            }
        }
    }

    private var slideImage: some View {
        Group {
            if slide.image.status == .ready, let path = slide.image.streamURL {
                AuthenticatedImageView(session: workspace.session, path: path, contentMode: .fit, transparentBackground: true)
            } else {
                VStack(spacing: 8) {
                    Image(systemName: "photo").font(.title)
                    Text("图片 · \(slide.image.status.title)").font(.subheadline)
                }.foregroundStyle(.secondary)
            }
        }
    }

    private var pageArrows: some View {
        Group {
            if album.slides.count > 1 {
                HStack {
                    stageButton("上一张", icon: "chevron.left") { step(-1) }
                        .disabled(index <= 0).opacity(index <= 0 ? 0.4 : 1)
                    Spacer()
                    stageButton("下一张", icon: "chevron.right") { step(1) }
                        .disabled(index + 1 >= album.slides.count).opacity(index + 1 >= album.slides.count ? 0.4 : 1)
                }.padding(.horizontal, 12)
            }
        }
    }

    @ViewBuilder private func liveControl(_ asset: AssetView) -> some View {
        if asset.status == .ready && (!canPlay(asset) || controls.video?.failure != nil) {
            Text("实况无法播放").font(.caption).padding(8)
                .vaultGlass(in: .capsule, variant: .clear)
            OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID,
                                 title: "导出实况", iconOnly: true)
                .buttonStyle(.plain)
                .vaultGlass(in: .circle, variant: .clear, interactive: true)
        } else {
            Button {
                zoom = 1
                controls.setLive(controls.livePlaying ? nil : asset)
            } label: {
                Label(asset.status == .ready ? "LIVE" : "实况 · \(asset.status.title)", systemImage: "livephoto")
                    .vaultNumber(.caption.weight(.semibold)).padding(.horizontal, 9).vaultHitTarget()
            }
            .buttonStyle(.plain)
            .vaultGlass(in: .capsule, variant: .clear, tint: controls.livePlaying ? VaultColors.preservedDot.opacity(0.55) : nil,
                        interactive: true)
            .disabled(asset.status != .ready)
        }
    }

    private var thumbnails: some View {
        ScrollViewReader { reader in
            ScrollView(.horizontal) {
                HStack(spacing: 8) {
                    ForEach(album.slides) { item in
                        Button {
                            index = item.index
                        } label: {
                            AuthenticatedImageView(session: workspace.session, path: item.image.streamURL)
                                .frame(width: 44, height: 44)
                                .clipShape(.rect(cornerRadius: 8))
                                .overlay(alignment: .bottomTrailing) {
                                    if item.liveVideo != nil {
                                        Circle().fill(VaultColors.preservedDot).frame(width: 7, height: 7)
                                            .padding(3).background(.black.opacity(0.8), in: .capsule)
                                    }
                                }
                                .overlay {
                                    if item.index == index {
                                        RoundedRectangle(cornerRadius: 8).strokeBorder(VaultColors.accent, lineWidth: 2)
                                    }
                                }
                        }
                        .accessibilityLabel("第 \(item.index + 1) 张" + (item.liveVideo == nil ? "" : "，实况"))
                        .accessibilityAddTraits(item.index == index ? [.isSelected] : [])
                        .buttonStyle(.plain)
                        .id(item.id)
                    }
                }.padding(.horizontal, 10).padding(.vertical, 7)
            }
            .scrollIndicators(.hidden)
            .onChange(of: index, initial: true) { reader.scrollTo(slide.id, anchor: .center) }
        }
    }

    private func musicBar(_ asset: AssetView) -> some View {
        HStack(spacing: 10) {
            Button(controls.musicPlaying ? "暂停背景音乐" : "播放背景音乐",
                   systemImage: controls.musicPlaying ? "pause.fill" : "play.fill", action: controls.toggleMusic)
                .labelStyle(.iconOnly).vaultHitTarget()
            VStack(alignment: .leading, spacing: 3) {
                Label(song.isEmpty ? "背景音乐" : song, systemImage: "music.note").lineLimit(1).font(.caption)
                if let player = controls.bgm?.player { PlayerSeekBar(player: player) }
                if let failure = controls.bgm?.failure {
                    Text(failure.message).font(.caption2).foregroundStyle(VaultColors.warnText)
                }
            }.frame(maxWidth: .infinity)
            Button(controls.muted ? "取消静音" : "静音", systemImage: controls.muted ? "speaker.slash" : "speaker.wave.2",
                   action: controls.toggleMute).labelStyle(.iconOnly).vaultHitTarget()
            OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID,
                                 title: "导出背景音乐", iconOnly: true).vaultHitTarget()
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 12).padding(.vertical, 8)
        .vaultGlass(in: .rect(cornerRadius: 18), variant: .clear, interactive: true)
        .padding(8)
    }

    private func canPlay(_ asset: AssetView) -> Bool {
        asset.status == .ready && asset.streamURL != nil
            && CodecCompatibility.check(codec: asset.videoCodec, isH265: asset.isH265).canPlay
    }

    private func step(_ direction: Int) {
        index = min(max(0, index + direction), album.slides.count - 1)
    }

    private func resetSlide() {
        zoom = 1
        pan = .zero
        momentaryLive = false
    }

    private func clampedPan(_ size: CGSize) -> CGSize {
        limitPan(pan + dragging, in: size)
    }

    private func limitPan(_ value: CGSize, in size: CGSize) -> CGSize {
        let x = size.width * (scale - 1) / 2
        let y = size.height * (scale - 1) / 2
        return CGSize(width: min(x, max(-x, value.width)), height: min(y, max(-y, value.height)))
    }
}

private func + (lhs: CGSize, rhs: CGSize) -> CGSize {
    CGSize(width: lhs.width + rhs.width, height: lhs.height + rhs.height)
}

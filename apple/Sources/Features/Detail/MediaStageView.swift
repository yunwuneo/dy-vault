import DyVaultCore
import SwiftUI

struct MediaStageControls {
    var video: AVPlayerSlot?
    var bgm: AVPlayerSlot?
    var muted = false
    var playing = false
    var musicPlaying = false
    var livePlaying = false
    var isLiveAlbum = false
    var slideLocked = false
    var slideProgress: Double = 0
    var attempted: Set<RecordID> = []
    var pictureInPicture: PlayerPictureInPicture?
    var togglePlay: () -> Void = {}
    var toggleMute: () -> Void = {}
    var toggleMusic: () -> Void = {}
    var setLive: (AssetView?) -> Void = { _ in }
    var lockSlide: () -> Void = {}
    var resumeAutoSlide: () -> Void = {}
    var attempt: (AssetView) -> Void = { _ in }
    var fullScreen: () -> Void = {}
}

struct MediaStageView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let summary: WorkSummary?
    let detail: WorkDetail?
    var immersive = false
    var active = true
    var smartFill = false
    var storageOffline = false
    @Binding var slideIndex: Int
    @Binding var zoom: CGFloat
    let controls: MediaStageControls
    let showRaw: (RawVariant) -> Void
    var tap: (() -> Void)?
    var onSwipePastEnd: (() -> Void)? = nil
    @State private var chromeVisible = true
    @State private var chromeRevision = 0
    @State private var seeking = false

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var album: AlbumPresentation? { detail.map { LiveAlbumMatcher.build(from: $0.mediaAssets) } }

    var body: some View {
        ZStack {
            (immersive ? VaultColors.immersiveCanvas : VaultColors.mediaStage).ignoresSafeArea()
            if storageOffline || workspace.storageOffline {
                storageOfflineCard
            } else if let summary {
                if let detail {
                    let work = detail.summary
                    if work.workType == .video, let asset = detail.mediaAssets.first(where: { $0.role == .videoPrimary }),
                       asset.status == .ready, asset.streamURL != nil, !work.metadataOnly,
                       !immersive || [.archived, .partial].contains(work.archiveStatus) {
                        video(work, asset: asset)
                    } else if let album, !album.slides.isEmpty, !work.isStub,
                              work.workType == .imageAlbum || work.workType == .liveAlbum {
                        AlbumStageView(workspace: workspace, work: work, album: album,
                                       song: [detail.music.title ?? work.musicTitle, detail.music.author ?? detail.musicAuthor]
                                        .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " — "),
                                       immersive: immersive, active: active, index: $slideIndex, zoom: $zoom,
                                       controls: controls, tap: tap, onSwipePastEnd: onSwipePastEnd)
                    } else {
                        unavailable(work, asset: detail.mediaAssets.first { $0.role == .videoPrimary })
                    }
                } else {
                    StageCover(session: workspace.session, work: summary)
                        .onTapGesture { tap?() }
                }
            }
        }
        .clipped()
        .environment(\.colorScheme, .dark)
    }

    @ViewBuilder private func video(_ work: WorkSummary, asset: AssetView) -> some View {
        let compatibility = CodecCompatibility.check(codec: asset.videoCodec, isH265: asset.isH265,
                                                     allowOverride: controls.attempted.contains(asset.id))
        if controls.video?.failure == .storageOffline {
            storageOfflineCard
        } else if !compatibility.canPlay || controls.video?.failure != nil {
            fallbackCover(work)
            fallbackCard(asset: asset, work: work, compatibility: compatibility, failure: controls.video?.failure)
        } else if active, let slot = controls.video {
            AuthenticatedVideoPlayer(slot: slot, pictureInPicture: controls.pictureInPicture,
                                     fillsFrame: shouldFill(asset)) {
                StageCover(session: workspace.session, work: work)
            }
            .id(asset.id)
            .contentShape(.rect)
            .modifier(StageTapModifier(immersive: immersive, onSingleTap: {
                if let tap { tap() }
                else {
                    withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.15)) { chromeVisible.toggle() }
                    chromeRevision += 1
                }
            }, onDoubleTap: {
                controls.togglePlay()
                revealChrome()
            }))
            .overlay(alignment: .bottom) {
                if !immersive {
                    let visible = chromeVisible || !controls.playing || seeking
                    videoControls(slot: slot, work: work, asset: asset)
                        .background { VaultColors.overlayScrimBottom.ignoresSafeArea(edges: .bottom).allowsHitTesting(false) }
                        .opacity(visible ? 1 : 0)
                        .allowsHitTesting(visible)
                        .accessibilityHidden(!visible)
                }
            }
            .task(id: ChromeTimer(revision: chromeRevision, playing: controls.playing && !seeking)) {
                guard !immersive && controls.playing && !seeking else { return }
                do { try await Task.sleep(for: .seconds(3)) } catch { return }
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) { chromeVisible = false }
            }
        } else {
            StageCover(session: workspace.session, work: work)
        }
    }

    private var storageOfflineCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("媒体库离线", systemImage: "externaldrive.badge.xmark").font(.headline)
            Text("作品资料仍可查看。媒体文件将在存储恢复后可用。").font(.callout)
            Button("排查存储", systemImage: "externaldrive") {
                workspace.router.closeWorkPresentation()
                workspace.router.openSettings(.storage(.overview))
            }.buttonStyle(.bordered)
        }
        .padding(14).vaultCard().padding()
    }

    private func shouldFill(_ asset: AssetView) -> Bool {
        guard immersive, smartFill, let width = asset.width, let height = asset.height, height > 0 else { return false }
        return (0.48...0.65).contains(Double(width) / Double(height))
    }

    private struct ChromeTimer: Equatable { let revision: Int; let playing: Bool }

    private func revealChrome() {
        chromeVisible = true
        chromeRevision += 1
    }

    private func videoControls(slot: AVPlayerSlot, work: WorkSummary, asset: AssetView) -> some View {
        VStack(spacing: compact ? 8 : 3) {
            PlayerSeekBar(player: slot.player, editingChanged: { value in
                seeking = value
                revealChrome()
            })
            VaultGlassGroup(spacing: 8) {
                HStack(spacing: 8) {
                    stageButton(controls.playing ? "暂停" : "播放", icon: controls.playing ? "pause.fill" : "play.fill") {
                        controls.togglePlay()
                        revealChrome()
                    }
                    stageButton(controls.muted ? "取消静音" : "静音", icon: controls.muted ? "speaker.slash.fill" : "speaker.wave.2.fill") {
                        controls.toggleMute()
                        revealChrome()
                    }
                    Spacer(minLength: 0)
                    Menu {
                        ForEach([Float(0.5), 0.75, 1, 1.25, 1.5, 2], id: \.self) { rate in
                            Button {
                                slot.setPlaybackRate(rate)
                                revealChrome()
                            } label: {
                                if slot.playbackRate == rate {
                                    Label(rate.formatted() + "×", systemImage: "checkmark")
                                } else {
                                    Text(rate.formatted() + "×")
                                }
                            }
                        }
                    } label: {
                        Text(slot.playbackRate.formatted() + "×")
                            .vaultNumber(.caption.weight(.semibold))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 10)
                            .vaultHitTarget()
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .vaultGlass(in: .capsule, variant: .clear, interactive: true)
                    if !compact {
                        if let pip = controls.pictureInPicture, pip.active || pip.possible {
                            stageButton(pip.active ? "退出画中画" : "画中画",
                                        icon: pip.active ? "pip.exit" : "pip.enter", action: pip.toggle)
                        }
                    }
                    OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID, iconOnly: true)
                        .buttonStyle(.plain)
                        .foregroundStyle(.white)
                        .vaultGlass(in: .circle, variant: .clear, interactive: true)
                    if !compact {
                        stageButton("切换全屏", icon: "arrow.up.left.and.arrow.down.right", action: controls.fullScreen)
                    }
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 10)
        .padding(.bottom, compact ? 14 : 12)
    }

    private func fallbackCover(_ work: WorkSummary) -> some View {
        StageCover(session: workspace.session, work: work)
            .blur(radius: 24).brightness(-0.48)
            .allowsHitTesting(false)
    }

    private func fallbackCard(asset: AssetView, work: WorkSummary, compatibility: CodecCompatibility,
                              failure: MediaPlaybackFailure?) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label {
                Text(failure?.message ?? "当前设备无法直接解码此视频编码")
            } icon: {
                Image(systemName: "film")
                    .foregroundStyle(compatibility == .unsupportedVVC ? VaultColors.overlayCodecText : .white)
            }
            .font(.headline)
            if compatibility == .unsupportedVVC {
                Text("这段视频使用 ByteVC2（VVC / H.266）。导出原文件后可使用支持 VVC 的播放器播放。")
                    .font(.subheadline).foregroundStyle(VaultColors.codecText)
                Text("可尝试 IINA、VLC、mpv 或 Infuse。")
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            Text(asset.technicalFacts).font(.caption.monospaced()).foregroundStyle(VaultColors.overlayCodecText)
            OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID).buttonStyle(.borderedProminent)
            if !compatibility.canPlay {
                Button("仍尝试原生播放") { controls.attempt(asset) }.buttonStyle(.bordered)
            } else if failure == .requestFailed || failure == .restartFromBeginning || failure == .assetNotReady {
                Button("重新加载") { controls.attempt(asset) }.buttonStyle(.bordered)
            }
            #if os(macOS)
            if compatibility == .unsupportedVVC {
                OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID,
                                     title: "在外部应用中打开", openExternally: true)
                    .buttonStyle(.bordered)
            }
            #endif
        }.modifier(StageFallbackCard(immersive: immersive))
    }

    private func unavailable(_ work: WorkSummary, asset: AssetView?) -> some View {
        ZStack {
            fallbackCover(work)
            VStack(alignment: .leading, spacing: 9) {
                let state = if work.metadataOnly {
                    StatusPresentation("仅元数据存根", .neutral, "archivebox")
                } else if work.archiveStatus == .archived {
                    StatusPresentation("暂无可播放媒体", .neutral, "film")
                } else { work.archiveStatus.presentation }
                Label(state.title, systemImage: state.icon).font(.headline)
                if let error = asset?.lastError, !error.isEmpty {
                    Text(Redactor.redact(error)).font(.caption).foregroundStyle(.secondary).lineLimit(3)
                }
                if let progress = workspace.liveDownloads.first(where: { $0.workID == work.id }) {
                    WorkDownloadProgress(event: progress)
                }
                if work.hasRawTombstone {
                    Button("查看失效存根 JSON", systemImage: "doc.text") { showRaw(.tombstone) }
                }
                if [.failed, .partial, .pending].contains(work.archiveStatus) {
                    WorkRetryMenu(workspace: workspace, work: work, title: "重试下载")
                }
            }.modifier(StageFallbackCard(immersive: immersive))
        }
    }
}

struct StageTapModifier: ViewModifier {
    let immersive: Bool
    let onSingleTap: () -> Void
    let onDoubleTap: () -> Void

    func body(content: Content) -> some View {
        if immersive {
            content.onTapGesture(perform: onSingleTap)
        } else {
            content
                .onTapGesture(count: 2, perform: onDoubleTap)
                .onTapGesture(perform: onSingleTap)
        }
    }
}

struct StageFallbackCard: ViewModifier {
    let immersive: Bool

    func body(content: Content) -> some View {
        content
            .padding(16)
            .frame(maxWidth: immersive ? 315 : 420, alignment: .leading)
            .vaultGlass(in: .rect(cornerRadius: 18), variant: .regular, fallbackFill: VaultColors.decodeCardSolid)
            .padding(.leading, 14).padding(.trailing, immersive ? 70 : 14)
    }
}

struct StageCover: View {
    let session: VaultSession
    let work: WorkSummary

    var body: some View {
        if work.coverOriginURL == nil && work.coverThumbURL == nil {
            Color.black.overlay {
                Image(systemName: work.workType.presentation.icon).font(.largeTitle).foregroundStyle(.white.opacity(0.35))
            }
            .accessibilityHidden(true)
        } else {
            AuthenticatedImageView(session: session, path: work.coverOriginURL, contentMode: .fit,
                                   fallbackPath: work.coverThumbURL, transparentBackground: true)
        }
    }
}

@MainActor
func stageButton(_ title: String, icon: String, selected: Bool = false, action: @escaping () -> Void) -> some View {
    Button(action: action) {
        Image(systemName: icon).font(.body.weight(.semibold)).vaultHitTarget()
    }
    .buttonStyle(.plain)
    .vaultGlass(in: .circle, variant: .clear, tint: selected ? VaultColors.preservedDot.opacity(0.5) : nil,
                interactive: true)
    .accessibilityLabel(title)
}

extension AssetView {
    var technicalFacts: String {
        let resolution = width.flatMap { w in height.map { "\(w)×\($0)" } }
        return [videoCodec ?? audioCodec, resolution, fps.map { "\($0.formatted()) fps" },
                bitrate.map { "\(($0 / 1000).formatted()) kb/s" }, gearName, fileSizeBytes.map(VaultFormat.bytes)]
            .compactMap { $0 }.joined(separator: " · ")
    }
}

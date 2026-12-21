import DyVaultCore
import SwiftUI

struct ImmersiveOverlayView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var sizeClass
    @AppStorage(ImmersivePreferences.fillKey) private var smartFill = false
    let workspace: VaultWorkspace
    let engine: ImmersiveFeedEngine
    let seed: FeedSeed
    let work: WorkSummary
    let detail: WorkDetail?
    let controls: MediaStageControls
    let close: () -> Void
    let inspect: () -> Void
    let showRaw: (RawVariant) -> Void
    let navigate: () -> Void
    let step: (Int) -> Bool
    @Binding var autoAdvance: Bool
    @Binding var clearScreen: Bool
    @State private var showScope = false
    @State private var fullCaption = false
    @State private var topicToOpen: String?
    @State private var showMusic = false
    @Binding var captionBounds: CGRect?
    @Namespace private var glassNamespace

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
    private var exportAsset: AssetView? {
        if work.workType == .video { return detail?.mediaAssets.first { $0.role == .videoPrimary && $0.status == .ready } }
        return slide?.image.status == .ready ? slide?.image : nil
    }

    var body: some View {
        GeometryReader { geometry in
            VStack {
                topBar
                Spacer(minLength: 4)
                if !clearScreen {
                    HStack(alignment: .bottom, spacing: 8) {
                        caption(maxHeight: geometry.size.height * 0.30).frame(maxWidth: 540, alignment: .leading)
                        Spacer(minLength: 0)
                        actions(condensed: geometry.size.height < 720)
                    }
                    .padding(.horizontal, 12)
                    if let player = controls.video?.player, work.workType == .video, controls.video?.failure == nil {
                        PlayerSeekBar(player: player, immersive: true).padding(.horizontal, 16)
                    } else if let album, album.slides.count > 1 {
                        albumProgress(album).padding(.horizontal, 16)
                    }
                }
            }
            .padding(.bottom, 8)
            .overlay(alignment: .bottom) {
                if clearScreen {
                    Group {
                        if let player = controls.video?.player, work.workType == .video, controls.video?.failure == nil {
                            PlayerSeekBar(player: player, passive: true)
                        } else if let album, album.slides.count > 1 {
                            ProgressView(value: Double(engine.slideIndex + 1), total: Double(album.slides.count))
                                .progressViewStyle(.linear)
                                .tint(.white)
                                .scaleEffect(y: 0.5)
                                .frame(height: 2)
                                .allowsHitTesting(false)
                                .accessibilityHidden(true)
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.bottom, 4)
                }
            }
            .background(alignment: .bottom) {
                if !clearScreen {
                    VaultColors.overlayScrimBottom.frame(height: min(geometry.size.height * 0.5, 400))
                        .ignoresSafeArea(edges: .bottom).allowsHitTesting(false)
                }
            }
        }
        .confirmationDialog("返回作品库搜索话题？", isPresented: Binding(
            get: { topicToOpen != nil }, set: { if !$0 { topicToOpen = nil } }
        ), titleVisibility: .visible, presenting: topicToOpen) { topic in
            Button("搜索 #\(topic)") {
                navigate()
                workspace.router.openLibrary(topic: topic)
            }
        }
    }

    private var topBar: some View {
        VaultGlassGroup(spacing: 8) {
            HStack(spacing: 8) {
                stageButton("返回作品库", icon: immersiveCloseIcon, action: close)
                Spacer(minLength: 0)
                if !clearScreen {
                    Button {
                        showScope.toggle()
                    } label: {
                        Text("\(scopeTitle) · \(engine.rawIndex + 1) / \(max(Int64(engine.items.count), engine.totalCount))")
                            .vaultNumber(.caption.weight(.semibold))
                            .foregroundStyle(.white)
                            .lineLimit(1).padding(.horizontal, 10).vaultHitTarget()
                    }
                    .buttonStyle(.plain).vaultGlass(in: .capsule, variant: .clear, interactive: true)
                    .popover(isPresented: $showScope) {
                        scopeDetails.presentationCompactAdaptation(.popover)
                    }
                    Spacer(minLength: 0)
                    stageButton(controls.muted ? "取消全局静音" : "全局静音",
                                icon: controls.muted ? "speaker.slash.fill" : "speaker.wave.2.fill", action: controls.toggleMute)
                    if compact {
                        Menu {
                            Toggle("自动连播", systemImage: "play.circle", isOn: $autoAdvance)
                            Toggle("智能铺满竖屏", systemImage: "arrow.up.left.and.arrow.down.right", isOn: $smartFill)
                            Divider()
                            Button("作品详情", systemImage: "info.circle", action: inspect)
                            if let url = work.trustedShareURL {
                                Link(destination: url) { Label("在抖音打开", systemImage: "safari") }
                            }
                            Button("复制作品 ID", systemImage: "document.on.document") {
                                copyWorkText(work.awemeID)
                                workspace.router.notify("已复制作品 ID")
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
                        .accessibilityLabel("播放选项")
                    } else {
                        stageButton(autoAdvance ? "自动连播已开启" : "开启自动连播",
                                    icon: autoAdvance ? "play.circle.fill" : "repeat.circle") {
                            autoAdvance.toggle()
                        }.accessibilityAddTraits(autoAdvance ? [.isSelected] : [])
                    }
                }
            }
        }
        .padding(.horizontal, 14).padding(.top, 8)
        .background { VaultColors.overlayScrimTop.ignoresSafeArea(edges: .top).allowsHitTesting(false) }
    }

    private var scopeDetails: some View {
        let filter = seed.filter
        let values = [scopeTitle, filter.sort.title, filter.q.map { "搜索 · \($0)" },
                      filter.accountID.flatMap { workspace.account($0)?.displayName },
                      filter.archiveStatus?.presentation.title, filter.workType?.presentation.title,
                      filter.codec == .all ? nil : filter.codec.title,
                      filter.authorSecUID == nil ? nil : "指定作者",
                      filter.publishedFrom.map { "起日 · \($0.formatted(date: .numeric, time: .omitted))" },
                      filter.publishedTo.map { "止日 · \($0.formatted(date: .numeric, time: .omitted))" },
                      filter.includeRemovedRelations ? nil : "仅源列表仍存在"].compactMap { $0 }
        return VStack(alignment: .leading, spacing: 7) {
            ForEach(values.indices, id: \.self) { Text(values[$0]).font(.subheadline) }
            Button("返回列表调整筛选", action: close).buttonStyle(.borderedProminent)
        }.padding(14)
    }

    private var scopeTitle: String {
        let filter = seed.filter
        if let id = filter.collectionID { return workspace.collections.first { $0.id == id }?.name ?? "收藏夹" }
        if filter.availability != .all { return filter.availability.title }
        return filter.source == .all ? "作品库" : filter.source.title
    }

    private func actions(condensed: Bool) -> some View {
        VaultGlassGroup(spacing: 10) {
            VStack(spacing: condensed ? 6 : 10) {
                if let author = work.authorSecUID, !author.isEmpty {
                    Menu {
                        Button("查看该作者全部作品", systemImage: "person.crop.circle") {
                            navigate()
                            workspace.router.openLibrary(author: author, authorName: work.displayAuthor)
                        }
                        Button("在检视栏查看作者资料", systemImage: "sidebar.trailing", action: inspect)
                    } label: {
                        WorkAvatarView(session: workspace.session, work: work, size: 42)
                            .overlay(Circle().strokeBorder(.white.opacity(0.7), lineWidth: 1.5)).vaultHitTarget()
                    }
                    .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                    .accessibilityLabel("作者 \(work.displayAuthor)")
                }
                if !compact, let detail {
                    let metrics = WorkMetric.metrics(detail.statistics)
                    let capturedAt = detail.snapshots.first?.capturedAt ?? work.lastSeenAt
                    if condensed {
                        Menu {
                            ForEach(metrics) { metric in
                                Text("\(metric.title) · \(metric.value?.formatted() ?? "无记录")")
                            }
                            Text("归档快照 · \(capturedAt.formatted())")
                        } label: {
                            Image(systemName: "chart.bar").vaultHitTarget()
                        }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden)
                        .vaultGlass(in: .circle, variant: .clear, interactive: true)
                        .accessibilityLabel("互动快照")
                    } else {
                        ViewThatFits(in: .vertical) {
                            VStack(spacing: 3) {
                                ForEach(metrics) { metric in
                                    WorkMetricButton(metric: metric, capturedAt: capturedAt, immersive: true)
                                }
                            }.fixedSize(horizontal: false, vertical: true)
                            stageButton("查看互动快照", icon: "chart.bar", action: inspect)
                        }
                    }
                }
                if let live {
                    if live.status == .ready && (!CodecCompatibility.check(codec: live.videoCodec, isH265: live.isH265).canPlay
                                                || controls.video?.failure != nil) {
                        OriginalFileExporter(session: workspace.session, asset: live, awemeID: work.awemeID,
                                             title: "实况无法播放，导出实况", iconOnly: true)
                            .buttonStyle(.plain).vaultGlass(in: .circle, variant: .clear, interactive: true)
                    } else {
                        stageButton(controls.livePlaying ? "停止锁播实况" : "锁播实况 LIVE", icon: "livephoto",
                                    selected: controls.livePlaying) {
                            controls.setLive(controls.livePlaying ? nil : live)
                        }
                        .glassEffectID("live", in: glassNamespace)
                        .disabled(live.status != .ready)
                    }
                }
                if let bgm = album?.bgm {
                    stageButton(controls.musicPlaying ? "暂停背景音乐" : "播放背景音乐",
                                icon: controls.musicPlaying ? "music.note.circle.fill" : "music.note.circle",
                                action: controls.toggleMusic)
                        .glassEffectID("bgm", in: glassNamespace)
                        .highPriorityGesture(LongPressGesture(minimumDuration: 0.38).exclusively(before: TapGesture())
                            .onEnded { result in
                                switch result {
                                case .first: showMusic = true
                                case .second: controls.toggleMusic()
                                }
                            })
                        .accessibilityAction(named: "背景音乐进度与导出") { showMusic = true }
                        .popover(isPresented: $showMusic) { musicPopover(bgm).presentationCompactAdaptation(.popover) }
                }
                stageButton("展开作品详情", icon: "info.circle", action: inspect)
                if let exportAsset {
                    OriginalFileExporter(session: workspace.session, asset: exportAsset, awemeID: work.awemeID, iconOnly: true)
                        .buttonStyle(.plain).vaultGlass(in: .circle, variant: .clear, interactive: true)
                        .contextMenu {
                            if let url = work.trustedShareURL { Link("在抖音打开原作品", destination: url) }
                            Button("复制作品 ID") {
                                copyWorkText(work.awemeID)
                                workspace.router.notify("已复制作品 ID")
                            }
                            if work.hasRawLatest { Button("查看原始 JSON") { showRaw(.latest) } }
                        }
                }
                #if os(macOS)
                HStack(spacing: 3) {
                    stageButton("上一条", icon: "chevron.up") { _ = step(-1) }.disabled(engine.rawIndex == 0)
                    stageButton("下一条", icon: "chevron.down") { _ = step(1) }
                        .disabled(engine.rawIndex + 1 >= engine.items.count && engine.nextCursor == nil)
                }
                #endif
            }
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    private func musicPopover(_ asset: AssetView) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            Label(work.musicTitle ?? "背景音乐", systemImage: "music.note").font(.subheadline.weight(.semibold))
            if let player = controls.bgm?.player { PlayerSeekBar(player: player) }
            if let failure = controls.bgm?.failure { Text(failure.message).font(.caption).foregroundStyle(.secondary) }
            OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID, title: "导出背景音乐")
        }.padding(12).frame(width: 260)
    }

    private func caption(maxHeight: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if work.preserved {
                Label("已留存 · " + work.availability.presentation.title, systemImage: "shield.checkered")
                    .font(.caption.weight(.semibold)).foregroundStyle(VaultColors.overlayPreservedText)
                    .padding(.horizontal, 8).padding(.vertical, 5)
                    .background(VaultColors.overlayPreservedBg, in: .capsule)
            } else if work.metadataOnly {
                Label("仅元数据存根", systemImage: "archivebox").font(.caption.weight(.semibold))
                    .padding(.horizontal, 8).padding(.vertical, 5)
                    .overlay(Capsule().strokeBorder(.white.opacity(0.65), style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            }
            if seed.filter.accountID == nil, workspace.showAccountContext, let owner = work.accounts.first,
               let account = workspace.account(owner.id) {
                VaultAccountBadge(account: account)
            }
            HStack(spacing: 6) {
                Text("@\(work.displayAuthor)").font(.headline).lineLimit(1)
                if let date = work.publishedAt {
                    Text(VaultFormat.shortDate(date)).vaultNumber(.caption).foregroundStyle(.white.opacity(0.75))
                }
            }
            if fullCaption {
                ScrollView {
                    Text(work.displayTitle).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
                }
                .frame(maxHeight: maxHeight)
                #if os(macOS)
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .named("immersiveDeck")) } action: { captionBounds = $0 }
                .onDisappear { captionBounds = nil }
                #endif
            } else {
                Text(work.displayTitle).lineLimit(3)
            }
            if work.descText.count > 70 || work.descText.contains("\n") {
                Button(fullCaption ? "收起文案" : "展开文案") {
                    withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) { fullCaption.toggle() }
                }.font(.caption.weight(.semibold)).buttonStyle(.plain)
            }
            if !work.hashtags.isEmpty {
                ScrollView(.horizontal) {
                    HStack(spacing: 5) {
                        ForEach(Array(work.hashtags.enumerated()), id: \.offset) { _, topic in
                            let tag = topic.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
                            Button {
                                topicToOpen = tag
                            } label: {
                                Text("#" + tag).lineLimit(1).padding(.horizontal, 7).padding(.vertical, 5)
                                    .background(.black.opacity(0.65), in: .capsule)
                            }.font(.caption).buttonStyle(.plain)
                        }
                    }
                }.scrollIndicators(.hidden)
            }
            if let error = engine.loadError {
                Button("重试加载更多作品", systemImage: "arrow.clockwise") { engine.loadNextPage() }
                    .font(.caption).help(vaultErrorMessage(error))
            } else if engine.isLoadingMore && engine.rawIndex >= engine.items.count - 1 {
                ProgressView("正在加载更多…").controlSize(.small)
            }
        }
        .foregroundStyle(.white)
        .padding(.bottom, 5)
    }

    private func albumProgress(_ album: AlbumPresentation) -> some View {
        HStack(spacing: 5) {
            if album.slides.count <= 12 {
                ForEach(album.slides.indices, id: \.self) { index in
                    Capsule().fill(.white.opacity(index == engine.slideIndex ? 1 : 0.33)).frame(height: 3)
                }
            } else {
                let base = max(0, min(engine.slideIndex - 3, album.slides.count - 7))
                ForEach(base..<min(base + 7, album.slides.count), id: \.self) { index in
                    Circle().fill(.white.opacity(index == engine.slideIndex ? 1 : 0.32)).frame(width: 5, height: 5)
                }
            }
            Text("\(engine.slideIndex + 1) / \(album.slides.count)").vaultNumber(.caption2)
                .padding(.horizontal, 6).padding(.vertical, 3).background(.black.opacity(0.65), in: .capsule)
        }.frame(height: 24)
        .accessibilityLabel("第 \(engine.slideIndex + 1) 张，共 \(album.slides.count) 张")
    }
}

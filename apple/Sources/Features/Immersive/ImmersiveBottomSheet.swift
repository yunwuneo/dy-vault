import DyVaultCore
import SwiftUI

enum ImmersiveSheetTab: String, CaseIterable, Identifiable {
    case detail = "详情"
    case actions = "更多"

    var id: Self { self }
}

struct ImmersiveBottomSheet: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace
    let work: WorkSummary
    let detail: WorkDetail?
    let failedDetail: Bool
    let controls: MediaStageControls
    let album: AlbumPresentation?
    let exportAsset: AssetView?
    @Binding var selectedTab: ImmersiveSheetTab
    @Binding var inspectorTab: WorkInspectorTab
    @Binding var rawExpanded: Bool
    @Binding var rawVariant: RawVariant
    @Binding var autoAdvance: Bool
    @Binding var smartFill: Bool
    @Binding var clearScreen: Bool
    @Binding var playbackRate: Double
    var rootOrder: RootFeedOrder? = nil
    var onToggleRootOrder: (() -> Void)? = nil
    var onReshuffleRootFeed: (() -> Void)? = nil
    var interactionPending = false
    var onToggleLike: (() -> Void)? = nil
    var onToggleBookmark: (() -> Void)? = nil
    var onSyncInteraction: (() -> Void)? = nil
    let closeSheet: () -> Void
    let openAuthor: () -> Void
    let retryDetail: () -> Void
    let navigateAway: () -> Void

    static let playbackRates: [Double] = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider().overlay(VaultColors.borderDefault)
            switch selectedTab {
            case .detail:
                detailContent
            case .actions:
                actionsContent
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .environment(\.colorScheme, .dark)
        .preferredColorScheme(.dark)
        .presentationDetents([.fraction(0.55), .large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(24)
        .presentationBackground(.ultraThinMaterial)
    }

    private var header: some View {
        HStack(spacing: 16) {
            HStack(spacing: 20) {
                ForEach(ImmersiveSheetTab.allCases) { tab in
                    let selected = selectedTab == tab
                    Button {
                        withAnimation(reduceMotion ? nil : VaultMotion.snap) {
                            selectedTab = tab
                        }
                    } label: {
                        VStack(spacing: 6) {
                            Text(tab.rawValue)
                                .font(.subheadline.weight(selected ? .semibold : .regular))
                                .foregroundStyle(selected ? VaultColors.textPrimary : VaultColors.textSecondary)
                            Capsule()
                                .fill(selected ? VaultColors.textPrimary : Color.clear)
                                .frame(width: 24, height: 2)
                        }
                        .frame(minHeight: 36)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(selected ? [.isSelected] : [])
                }
            }
            Spacer(minLength: 0)
            Button("关闭", systemImage: "xmark") {
                closeSheet()
            }
            .labelStyle(.iconOnly)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(VaultColors.textSecondary)
            .frame(width: 32, height: 32)
            .background(VaultColors.secondaryButtonFill, in: .circle)
            .overlay(Circle().strokeBorder(VaultColors.borderDefault, lineWidth: 0.5))
            .buttonStyle(.plain)
            .accessibilityLabel("关闭面板")
        }
        .padding(.horizontal, 18)
        .padding(.top, 14)
        .padding(.bottom, 8)
    }

    @ViewBuilder private var detailContent: some View {
        if let detail {
            WorkInspectorView(
                workspace: workspace,
                detail: detail,
                tab: $inspectorTab,
                rawExpanded: $rawExpanded,
                rawVariant: $rawVariant,
                showsSegmentedHeader: false,
                embeddedInDarkSheet: true,
                interactionPending: interactionPending,
                onToggleLike: onToggleLike,
                onToggleBookmark: onToggleBookmark,
                onSyncInteraction: onSyncInteraction,
                onNavigate: navigateAway
            )
            .id(detail.id)
        } else if failedDetail {
            VStack(spacing: 12) {
                Image(systemName: "exclamationmark.triangle")
                    .font(.title2)
                    .foregroundStyle(VaultColors.warnText)
                Text("无法载入作品详情")
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
                Button("重新加载", action: retryDetail)
                    .buttonStyle(.bordered)
            }
            .padding(32)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ProgressView("正在载入作品…")
                .tint(VaultColors.textSecondary)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private var actionsContent: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if work.workType == .video, controls.video?.failure == nil {
                    speedBar
                }

                controlGrid

                actionList
            }
            .padding(16)
        }
    }

    private var speedBar: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("倍速")
                .font(.caption.weight(.medium))
                .foregroundStyle(VaultColors.textSecondary)
            HStack(spacing: 6) {
                ForEach(Self.playbackRates, id: \.self) { rate in
                    let active = abs(playbackRate - rate) < 0.01
                    Button {
                        withAnimation(reduceMotion ? nil : VaultMotion.feedback) {
                            playbackRate = rate
                            controls.video?.setPlaybackRate(Float(rate))
                        }
                    } label: {
                        Text(ImmersivePlaybackFormat.rateLabel(rate))
                            .vaultNumber(.caption.weight(active ? .semibold : .medium))
                            .foregroundStyle(active ? VaultColors.ctaForeground : VaultColors.textPrimary)
                            .frame(maxWidth: .infinity)
                            .frame(height: 36)
                            .background(
                                active ? VaultColors.ctaFill : VaultColors.secondaryButtonFill,
                                in: .rect(cornerRadius: 10, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .strokeBorder(active ? Color.clear : VaultColors.borderDefault, lineWidth: 0.5)
                            )
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(active ? [.isSelected] : [])
                }
            }
        }
    }

    private var controlGrid: some View {
        LazyVGrid(columns: [
            GridItem(.flexible(), spacing: 10),
            GridItem(.flexible(), spacing: 10),
        ], spacing: 10) {
            controlTile(
                title: "清屏模式",
                subtitle: clearScreen ? "已开启" : "隐藏界面",
                icon: clearScreen ? "eye" : "eye.slash",
                active: clearScreen
            ) {
                clearScreen.toggle()
                closeSheet()
            }

            controlTile(
                title: "自动连播",
                subtitle: autoAdvance ? "播完切换" : "循环播放",
                icon: autoAdvance ? "play.circle.fill" : "repeat",
                active: autoAdvance
            ) {
                autoAdvance.toggle()
            }

            controlTile(
                title: smartFill ? "智能铺满" : "完整适应",
                subtitle: smartFill ? "竖屏填满" : "保留全画幅",
                icon: smartFill ? "arrow.up.left.and.arrow.down.right" : "aspectratio",
                active: smartFill
            ) {
                smartFill.toggle()
            }

            controlTile(
                title: "全局静音",
                subtitle: controls.muted ? "已静音" : "声音开启",
                icon: controls.muted ? "speaker.slash.fill" : "speaker.wave.2",
                active: controls.muted
            ) {
                controls.toggleMute()
            }
        }
    }

    private func controlTile(
        title: String,
        subtitle: String,
        icon: String,
        active: Bool,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.body.weight(.medium))
                    .foregroundStyle(active ? VaultColors.textPrimary : VaultColors.textSecondary)
                    .frame(width: 24)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(VaultColors.textPrimary)
                        .lineLimit(1)
                    Text(subtitle)
                        .font(.caption2)
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .background(
                active ? Color.white.opacity(0.14) : VaultColors.secondaryButtonFill,
                in: .rect(cornerRadius: 12, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(active ? Color.white.opacity(0.28) : VaultColors.borderDefault, lineWidth: 0.5)
            )
            .contentShape(.rect(cornerRadius: 12, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(active ? [.isSelected] : [])
    }

    private var actionList: some View {
        VStack(spacing: 0) {
            if let rootOrder, let onToggleRootOrder {
                Button {
                    closeSheet()
                    onToggleRootOrder()
                } label: {
                    sheetRowContent(
                        title: rootOrder == .random ? "切换为最近发现" : "切换为随机推荐",
                        icon: rootOrder == .random ? "clock" : "shuffle",
                        trailing: nil
                    )
                }
                .buttonStyle(.plain)
                rowDivider
                if rootOrder == .random, let onReshuffleRootFeed {
                    Button {
                        closeSheet()
                        onReshuffleRootFeed()
                    } label: {
                        sheetRowContent(title: "换一批随机", icon: "arrow.clockwise", trailing: nil)
                    }
                    .buttonStyle(.plain)
                    rowDivider
                }
            }

            if let exportAsset {
                OriginalFileExporter(
                    session: workspace.session,
                    asset: exportAsset,
                    awemeID: work.awemeID,
                    title: "导出原文件"
                )
                .buttonStyle(SheetActionRowStyle())
                rowDivider
            }

            if let bgm = album?.bgm {
                VStack(alignment: .leading, spacing: 8) {
                    Button {
                        controls.toggleMusic()
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: controls.musicPlaying ? "pause.circle" : "music.note")
                                .font(.subheadline)
                                .foregroundStyle(VaultColors.textSecondary)
                                .frame(width: 22)
                            Text(controls.musicPlaying ? "暂停背景音乐" : "播放背景音乐")
                                .font(.subheadline)
                                .foregroundStyle(VaultColors.textPrimary)
                            Spacer()
                            if let title = work.musicTitle, !title.isEmpty {
                                Text(title)
                                    .font(.caption)
                                    .foregroundStyle(VaultColors.textSecondary)
                                    .lineLimit(1)
                            }
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 13)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)

                    if let bgmPlayer = controls.bgm?.player {
                        PlayerSeekBar(player: bgmPlayer)
                            .padding(.horizontal, 14)
                    }

                    OriginalFileExporter(
                        session: workspace.session,
                        asset: bgm,
                        awemeID: work.awemeID,
                        title: "导出背景音乐"
                    )
                    .buttonStyle(.borderless)
                    .font(.caption)
                    .foregroundStyle(VaultColors.textSecondary)
                    .padding(.leading, 48)
                    .padding(.trailing, 14)
                    .padding(.bottom, 10)
                }
                rowDivider
            }

            Button(action: openAuthor) {
                sheetRowContent(title: "进入作者主页", icon: "person.crop.circle", trailing: work.displayAuthor)
            }
            .buttonStyle(.plain)

            if let url = work.trustedShareURL {
                rowDivider
                Link(destination: url) {
                    sheetRowContent(title: "在抖音打开", icon: "safari", trailing: nil)
                }
            }

            rowDivider
            Button {
                copyWorkText(work.awemeID)
                workspace.router.notify("已复制作品 ID")
                closeSheet()
            } label: {
                sheetRowContent(title: "复制作品 ID", icon: "document.on.document", trailing: work.awemeID)
            }
            .buttonStyle(.plain)

            if work.canRetryMedia && [.failed, .partial, .pending].contains(work.archiveStatus) {
                rowDivider
                WorkRetryMenu(workspace: workspace, work: work, title: "重试失败资产")
                    .buttonStyle(SheetActionRowStyle())
            }
        }
        .background(VaultColors.surface, in: .rect(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(VaultColors.borderDefault, lineWidth: 0.5)
        )
    }

    private var rowDivider: some View {
        Divider().overlay(VaultColors.borderDefault).padding(.leading, 48)
    }

    private func sheetRowContent(title: String, icon: String, trailing: String?) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.subheadline)
                .foregroundStyle(VaultColors.textSecondary)
                .frame(width: 22)
            Text(title)
                .font(.subheadline)
                .foregroundStyle(VaultColors.textPrimary)
            Spacer(minLength: 8)
            if let trailing, !trailing.isEmpty {
                Text(trailing)
                    .font(.caption.monospaced())
                    .foregroundStyle(VaultColors.textTertiary)
                    .lineLimit(1)
            }
            Image(systemName: "chevron.right")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(VaultColors.textTertiary)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 13)
        .contentShape(.rect)
    }
}

private struct SheetActionRowStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .labelStyle(SheetRowLabelStyle())
            .font(.subheadline)
            .foregroundStyle(VaultColors.textPrimary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.vertical, 13)
            .opacity(configuration.isPressed ? 0.65 : 1)
            .contentShape(.rect)
    }
}

private struct SheetRowLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 12) {
            configuration.icon
                .foregroundStyle(VaultColors.textSecondary)
                .frame(width: 22)
            configuration.title
            Spacer(minLength: 0)
            Image(systemName: "chevron.right")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(VaultColors.textTertiary)
        }
    }
}

enum ImmersivePlaybackFormat {
    static func rateLabel(_ rate: Double) -> String {
        if abs(rate - rate.rounded()) < 0.001 {
            return "\(Int(rate.rounded())).0×"
        }
        return "\(rate.formatted())×"
    }
}

struct ImmersiveDesktopActionsPopover: View {
    let workspace: VaultWorkspace
    let work: WorkSummary
    let controls: MediaStageControls
    let album: AlbumPresentation?
    let exportAsset: AssetView?
    @Binding var autoAdvance: Bool
    @Binding var smartFill: Bool
    @Binding var clearScreen: Bool
    @Binding var playbackRate: Double
    let closePopover: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if work.workType == .video, controls.video?.failure == nil {
                VStack(alignment: .leading, spacing: 6) {
                    Text("倍速").font(.caption).foregroundStyle(VaultColors.textSecondary)
                    HStack(spacing: 4) {
                        ForEach(ImmersiveBottomSheet.playbackRates, id: \.self) { rate in
                            let active = abs(playbackRate - rate) < 0.01
                            Button {
                                playbackRate = rate
                                controls.video?.setPlaybackRate(Float(rate))
                            } label: {
                                Text(ImmersivePlaybackFormat.rateLabel(rate))
                                    .vaultNumber(.caption2.weight(active ? .semibold : .medium))
                                    .foregroundStyle(active ? VaultColors.ctaForeground : VaultColors.textPrimary)
                                    .padding(.horizontal, 6)
                                    .frame(height: 28)
                                    .background(active ? VaultColors.ctaFill : VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 7))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }

            Divider()

            Toggle("自动连播", systemImage: "play.circle", isOn: $autoAdvance)
            Toggle("智能铺满竖屏", systemImage: "arrow.up.left.and.arrow.down.right", isOn: $smartFill)
            Toggle("清屏模式", systemImage: "eye.slash", isOn: Binding(
                get: { clearScreen },
                set: { newValue in
                    clearScreen = newValue
                    if newValue { closePopover() }
                }
            ))

            if let bgm = album?.bgm {
                Divider()
                Text(work.musicTitle ?? "背景音乐").font(.caption.weight(.semibold)).lineLimit(1)
                if let player = controls.bgm?.player {
                    PlayerSeekBar(player: player)
                }
                OriginalFileExporter(session: workspace.session, asset: bgm, awemeID: work.awemeID, title: "导出背景音乐")
            }

            Divider()

            if let exportAsset {
                OriginalFileExporter(session: workspace.session, asset: exportAsset, awemeID: work.awemeID, title: "导出原文件")
            }
            if let url = work.trustedShareURL {
                Link(destination: url) {
                    Label("在抖音打开", systemImage: "safari")
                }
            }
            Button("复制作品 ID", systemImage: "document.on.document") {
                copyWorkText(work.awemeID)
                workspace.router.notify("已复制作品 ID")
                closePopover()
            }
        }
        .font(.subheadline)
        .padding(14)
        .frame(width: 280)
        .environment(\.colorScheme, .dark)
        .preferredColorScheme(.dark)
    }
}

import DyVaultCore
import SwiftUI

struct WorkCardView: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var hovered = false
    let workspace: VaultWorkspace
    let work: WorkSummary
    let open: () -> Void
    let immerse: () -> Void

    private var progress: DownloadProgressEvent? {
        workspace.liveDownloads.first { $0.workID == work.id }
    }

    private var stateBadge: StatusPresentation? {
        [.archived, .metadataOnly].contains(work.archiveStatus) ? nil : work.archiveStatus.presentation
    }

    private var codec: String? {
        let name = work.primaryCodec?.lowercased() ?? ""
        // Only badge VVC (H.266) on covers since it requires external playback; HEVC plays natively on Apple devices.
        if ["bytevc2", "vvc", "h266", "vvc1", "vvi1"].contains(name) { return "VVC" }
        return nil
    }

    private var wide: Bool {
        guard let width = work.primaryWidth, let height = work.primaryHeight, height > 0 else { return false }
        return Double(width) / Double(height) > 1.25
    }

    var body: some View {
        Button(action: open) {
            VStack(alignment: .leading, spacing: 0) {
                cover
                VStack(alignment: .leading, spacing: 6) {
                    Text(work.displayTitle).font(.subheadline.weight(.medium))
                        .lineLimit(2, reservesSpace: !typeSize.isAccessibilitySize)
                    HStack(spacing: 5) {
                        WorkAvatarView(session: workspace.session, work: work)
                        Text(work.displayAuthor).font(.caption).lineLimit(1)
                        Spacer(minLength: 0)
                        if let date = work.publishedAt {
                            Text(VaultFormat.shortDate(date)).vaultNumber(.caption2).lineLimit(1)
                        }
                    }.foregroundStyle(VaultColors.textSecondary)
                }.padding(10)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .vaultCard(radius: 14)
            .clipShape(.rect(cornerRadius: 14, style: .continuous))
            .contentShape(.rect(cornerRadius: 14, style: .continuous))
            .overlay {
                if hovered {
                    RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(VaultColors.borderStrong, lineWidth: 1)
                }
            }
        }
        .buttonStyle(.plain)
        .contentShape(.rect(cornerRadius: 14, style: .continuous))
        .onHover { hovered = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([work.displayTitle, work.workType.presentation.title, mediaFacts?.text,
                             work.displayAuthor, work.publishedAt.map(VaultFormat.shortDate),
                             work.preserved ? "已留存" : nil, work.archiveStatus.presentation.title]
            .compactMap { $0 }.joined(separator: "，"))
        .contextMenu {
            Button("查看作品详情", systemImage: "info.circle", action: open)
            Button("从此处沉浸式刷库", systemImage: "play.rectangle.on.rectangle", action: immerse)
            if let author = work.authorSecUID {
                Button("查看作者", systemImage: "person.crop.circle") {
                    workspace.router.openLibrary(author: author, authorName: work.displayAuthor)
                }
            }
            if let url = work.trustedShareURL { Link("在抖音打开原作品", destination: url) }
            if work.canRetryMedia && [.failed, .partial, .pending].contains(work.archiveStatus) {
                WorkRetryMenu(workspace: workspace, work: work, title: "重试下载")
            }
            Button("复制作品 ID", systemImage: "document.on.document") {
                copyWorkText(work.awemeID)
                workspace.router.notify("已复制作品 ID")
            }
        }
    }

    private var cover: some View {
        Color.clear.aspectRatio(3.0 / 4.0, contentMode: .fit)
            .overlay {
                ZStack {
                    if wide {
                        coverImage(.fill).scaleEffect(1.12).blur(radius: 18).brightness(-0.35)
                    }
                    coverImage(wide ? .fit : .fill)
                }
                .clipped()
            }
            .clipped()
            .contentShape(.rect)
            .overlay(alignment: .top) {
                HStack(alignment: .top, spacing: 2) {
                    if work.preserved {
                        pill("已留存", icon: "shield.checkered", color: VaultColors.overlayPreservedText,
                             fill: VaultColors.overlayPreservedBg, border: VaultColors.overlayPreservedBorder)
                    } else if work.metadataOnly {
                        pill("仅元数据", icon: "archivebox").overlay {
                            Capsule().strokeBorder(.white.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                        }
                    }
                    Spacer(minLength: 0)
                    if let stateBadge {
                        pill(stateBadge.title, icon: stateBadge.icon)
                    } else if let codec, !work.preserved, !work.metadataOnly {
                        pill(codec, icon: nil, color: VaultColors.overlayCodecText)
                    }
                }.padding(7)
            }
            .overlay(alignment: .bottomTrailing) {
                if (stateBadge == nil || (!work.preserved && !work.metadataOnly)), let mediaFacts {
                    pill(mediaFacts.text, icon: mediaFacts.icon).padding(7)
                }
            }
            .overlay(alignment: .bottom) {
                if let progress, [.pending, .downloading, .partial].contains(work.archiveStatus) {
                    WorkDownloadProgress(event: progress, compact: true).tint(VaultColors.accent)
                }
            }
    }

    private func coverImage(_ mode: ContentMode) -> some View {
        AuthenticatedImageView(session: workspace.session, path: work.coverThumbURL, contentMode: mode,
                               fallbackPath: work.coverOriginURL, transparentBackground: wide && mode == .fit)
    }

    private var mediaFacts: (text: String, icon: String)? {
        switch work.workType {
        case .video:
            work.durationMS.map { (VaultFormat.mediaTime(Double($0) / 1000), "play.fill") }
        case .imageAlbum: (work.imageCount.formatted(), "photo.on.rectangle")
        case .liveAlbum: (work.livePhotoCount.formatted(), "livephoto")
        case .unknown: nil
        }
    }

    private func pill(_ title: String, icon: String?, color: Color = VaultColors.overlayPillText,
                      fill: Color = VaultColors.overlayPillBg, border: Color = VaultColors.overlayPillBorder) -> some View {
        HStack(spacing: 3) {
            if let icon { Image(systemName: icon) }
            Text(title).lineLimit(1).monospacedDigit()
        }
        .font(.caption2.weight(.semibold)).foregroundStyle(color)
        .padding(.horizontal, 6).padding(.vertical, 4)
        .background(fill, in: .capsule)
        .overlay(Capsule().strokeBorder(border))
    }
}

struct WorkRetryMenu: View {
    let workspace: VaultWorkspace
    let work: WorkSummary
    var title = "重试作品失败资产"

    var body: some View {
        let owners = Set(work.accounts.map(\.id))
        let accounts = workspace.accounts.filter { !$0.isArchived && (owners.isEmpty || owners.contains($0.id)) }
        if work.canRetryMedia {
            if accounts.count > 1 {
                Menu(title, systemImage: "arrow.clockwise") {
                    ForEach(accounts) { account in
                        Button(account.displayName) { workspace.retry(work, accountID: account.id) }
                            .disabled(!workspace.canRetry(account))
                    }
                }.disabled(workspace.mutationPending || workspace.writePause != nil)
            } else {
                Button(title, systemImage: "arrow.clockwise") {
                    workspace.retry(work, accountID: accounts.first?.id)
                }
                .disabled(workspace.mutationPending || workspace.writePause != nil || accounts.first.map(workspace.canRetry) != true)
            }
        }
    }
}

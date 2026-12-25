import DyVaultCore
import SwiftUI

struct CompactWorkTileView: View {
    let workspace: VaultWorkspace
    let work: WorkSummary
    var cornerRadius: CGFloat = 0
    var onTap: () -> Void
    var onOpenDetail: (() -> Void)?
    var onOpenAuthor: ((AuthorRoute) -> Void)?

    private var wide: Bool {
        guard let width = work.primaryWidth, let height = work.primaryHeight, height > 0 else { return false }
        return Double(width) / Double(height) > 1.25
    }

    private var liveProgress: DownloadProgressEvent? {
        workspace.liveDownloads.first { $0.workID == work.id }
    }

    private var tileBadge: (icon: String, text: String, color: Color)? {
        if work.archiveStatus == .failed {
            return ("exclamationmark.triangle", "失败", VaultColors.dangerText)
        }
        if [.downloading, .pending].contains(work.archiveStatus) {
            return ("arrow.down.circle", "下载中", .white)
        }
        if work.metadataOnly {
            return ("archivebox", "存根", .white.opacity(0.88))
        }
        switch work.workType {
        case .video:
            if let duration = work.durationMS {
                return ("play", VaultFormat.mediaTime(Double(duration) / 1000), .white)
            }
            return ("play", "", .white)
        case .imageAlbum:
            return ("photo.on.rectangle", work.imageCount.formatted(), .white)
        case .liveAlbum:
            let count = work.livePhotoCount > 0 ? work.livePhotoCount : work.imageCount
            return ("livephoto", count.formatted(), .white)
        case .unknown:
            return nil
        }
    }

    private var accessibilityText: String {
        [
            work.displayTitle,
            work.workType.presentation.title,
            tileBadge.flatMap { badge in
                badge.text.isEmpty ? nil : badge.text
            },
            work.displayAuthor,
            work.preserved ? "已留存" : nil,
            work.archiveStatus.presentation.title,
        ]
        .compactMap { $0 }
        .joined(separator: "，")
    }

    var body: some View {
        Button(action: onTap) {
            Color.clear
                .aspectRatio(3.0 / 4.0, contentMode: .fit)
                .overlay {
                    ZStack {
                        VaultColors.mediaPlaceholder
                        if wide {
                            coverImage(.fill)
                                .scaleEffect(1.12)
                                .blur(radius: 16)
                                .brightness(-0.36)
                        }
                        coverImage(wide ? .fit : .fill)
                    }
                    .clipped()
                }
                .overlay(alignment: .bottom) {
                    LinearGradient(
                        colors: [.clear, Color.black.opacity(0.58)],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                    .frame(height: 32)
                    .allowsHitTesting(false)
                }
                .overlay(alignment: .bottomLeading) {
                    if let badge = tileBadge {
                        HStack(spacing: 3) {
                            Image(systemName: badge.icon)
                                .font(.system(size: 10, weight: .semibold))
                            if !badge.text.isEmpty {
                                Text(badge.text)
                                    .font(.system(size: 11, weight: .semibold).monospacedDigit())
                                    .lineLimit(1)
                            }
                        }
                        .foregroundStyle(badge.color)
                        .shadow(color: .black.opacity(0.45), radius: 2, y: 1)
                        .padding(.horizontal, 6)
                        .padding(.bottom, 6)
                        .allowsHitTesting(false)
                    }
                }
                .overlay(alignment: .bottom) {
                    if let progress = liveProgress, [.downloading, .pending].contains(work.archiveStatus) {
                        GeometryReader { proxy in
                            let ratio: CGFloat = if let total = progress.bytesTotal, total > 0 {
                                CGFloat(VaultFormat.ratio(progress.bytesDownloaded, total))
                            } else {
                                0.35
                            }
                            ZStack(alignment: .leading) {
                                Color.white.opacity(0.18)
                                Color.white.frame(width: proxy.size.width * ratio)
                            }
                        }
                        .frame(height: 2)
                        .allowsHitTesting(false)
                    }
                }
                .clipShape(.rect(cornerRadius: cornerRadius, style: .continuous))
                .contentShape(.rect(cornerRadius: cornerRadius, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
        .contextMenu {
            Button("打开详情", systemImage: "info.circle") {
                if let onOpenDetail { onOpenDetail() }
                else { workspace.router.showWork(work.id) }
            }
            if let secUID = work.authorSecUID, !secUID.isEmpty {
                Button("查看作者", systemImage: "person.crop.circle") {
                    if let onOpenAuthor {
                        onOpenAuthor(.init(
                            secUID: secUID,
                            nickname: work.displayAuthor,
                            uniqueID: work.authorUniqueID,
                            avatarURL: work.authorAvatarURL,
                            signature: nil,
                            ipLabel: nil
                        ))
                    } else {
                        workspace.router.openLibrary(author: secUID, authorName: work.displayAuthor)
                    }
                }
            }
            if let url = work.trustedShareURL {
                Link("在抖音打开", destination: url)
            }
            if work.canRetryMedia && [.failed, .partial, .pending].contains(work.archiveStatus) {
                WorkRetryMenu(workspace: workspace, work: work, title: "重试下载")
            }
            Button("复制作品 ID", systemImage: "document.on.document") {
                copyWorkText(work.awemeID)
                workspace.router.notify("已复制作品 ID")
            }
        }
    }

    private func coverImage(_ mode: ContentMode) -> some View {
        AuthenticatedImageView(
            session: workspace.session,
            path: work.coverThumbURL,
            contentMode: mode,
            fallbackPath: work.coverOriginURL,
            transparentBackground: wide && mode == .fit
        )
    }
}

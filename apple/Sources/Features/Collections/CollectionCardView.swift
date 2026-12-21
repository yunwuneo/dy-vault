import DyVaultCore
import SwiftUI

struct CollectionCardView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let collection: CollectionView
    let showsAccount: Bool

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var accountDisplayName: String? {
        guard showsAccount else { return nil }
        return workspace.account(collection.accountID)?.displayName ?? collection.accountNickname ?? collection.accountLabel
    }

    var body: some View {
        Button {
            workspace.router.openCollection(collection.id)
        } label: {
            VStack(alignment: .leading, spacing: 0) {
                Color.clear.aspectRatio(1, contentMode: .fit)
                    .overlay {
                        collage
                            .saturation(collection.isRemoved ? 0.6 : 1)
                            .brightness(collection.isRemoved ? -0.10 : 0)
                    }
                    .overlay(alignment: .top) { badges.padding(7) }
                    .clipped()
                    .contentShape(.rect)
                VStack(alignment: .leading, spacing: compact ? 4 : 6) {
                    Text(collection.name)
                        .font(compact ? .subheadline.weight(.semibold) : .headline)
                        .lineLimit(1)
                    if compact {
                        let countText = "\(collection.archivedWorks.formatted()) / \(collection.reportedItemCount?.formatted() ?? "—") 已归档"
                        let meta = [countText, accountDisplayName].compactMap { $0 }.joined(separator: " · ")
                        Text(meta)
                            .vaultNumber(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    } else {
                        if showsAccount { CollectionAccountBadge(workspace: workspace, collection: collection) }
                        CollectionCoverage(collection: collection)
                        timeLabel.font(.caption2).foregroundStyle(.secondary)
                    }
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .clipShape(.rect(cornerRadius: VaultRadius.lg, style: .continuous))
            .contentShape(.rect(cornerRadius: VaultRadius.lg, style: .continuous))
            .vaultCard(radius: VaultRadius.lg)
        }
        .buttonStyle(.plain)
        .contentShape(.rect(cornerRadius: VaultRadius.lg, style: .continuous))
        .accessibilityElement(children: .combine)
    }

    private var collage: some View {
        let paths = Array(collection.coverThumbURLs.prefix(4))
        return GeometryReader { geometry in
            let half = max(0, (geometry.size.width - 2) / 2)
            let row = max(0, (geometry.size.height - 2) / 2)
            switch paths.count {
            case 1:
                thumbnail(paths[0])
            case 2, 3, 4:
                HStack(spacing: 2) {
                    VStack(spacing: 2) {
                        thumbnail(paths[0])
                        if paths.count == 4 { thumbnail(paths[2]).frame(height: row) }
                    }.frame(width: half)
                    VStack(spacing: 2) {
                        thumbnail(paths[1])
                        if paths.count > 2 { thumbnail(paths[paths.count - 1]).frame(height: row) }
                    }.frame(width: half)
                }
            default:
                VaultColors.mediaPlaceholder.overlay {
                    Image(systemName: "folder").font(.system(size: 34, weight: .light))
                        .foregroundStyle(VaultColors.textTertiary)
                }.accessibilityHidden(true)
            }
        }
    }

    private func thumbnail(_ path: String) -> some View {
        AuthenticatedImageView(session: workspace.session, path: path)
    }

    private var badges: some View {
        HStack(alignment: .top, spacing: 3) {
            if collection.isRemoved || collection.accountArchivedAt != nil {
                Label("只读快照", systemImage: "archivebox")
                    .lineLimit(1).foregroundStyle(VaultColors.overlayPillText).padding(5)
                    .background(VaultColors.overlayPillBg, in: .capsule)
                    .overlay(Capsule().strokeBorder(VaultColors.overlayPillBorder))
            }
            Spacer(minLength: 0)
            if collection.unavailableWorks > 0 {
                Label(collection.unavailableWorks.formatted(), systemImage: "shield.checkered")
                    .monospacedDigit().foregroundStyle(VaultColors.overlayPreservedText).padding(5)
                    .background(VaultColors.overlayPreservedBg, in: .capsule)
                    .overlay(Capsule().strokeBorder(VaultColors.overlayPreservedBorder))
                    .accessibilityLabel("\(collection.unavailableWorks) 条失效作品已留存")
            }
        }.font(.caption2.weight(.semibold))
    }

    @ViewBuilder private var timeLabel: some View {
        if let date = collection.removedAt {
            Text("源夹移除于 \(date, style: .relative)前")
        } else if let date = collection.lastSyncAt {
            Text("同步于 \(date, style: .relative)前")
        } else {
            Text("尚未同步")
        }
    }
}

struct CollectionAccountBadge: View {
    let workspace: VaultWorkspace
    let collection: CollectionView

    var body: some View {
        if let account = workspace.account(collection.accountID) {
            VaultAccountBadge(account: account)
        } else {
            Label(collection.accountNickname ?? collection.accountLabel, systemImage: "person.crop.circle")
                .font(.caption)
        }
    }
}

struct CollectionCoverage: View {
    let collection: CollectionView

    private var ratio: Double {
        guard let count = collection.reportedItemCount else { return 0 }
        return count == 0 ? 1 : VaultFormat.ratio(collection.archivedWorks, count)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("\(collection.archivedWorks.formatted()) / \(collection.reportedItemCount?.formatted() ?? "—") 已归档")
                .vaultNumber(.caption).foregroundStyle(.secondary)
            GeometryReader { geometry in
                Capsule().fill(VaultColors.surfaceSubtle)
                    .overlay(alignment: .leading) {
                        Capsule().fill(ratio == 1 && !collection.isRemoved ? VaultColors.okDot : VaultColors.progressDot)
                            .frame(width: geometry.size.width * ratio)
                    }
            }.frame(height: 3).accessibilityHidden(true)
        }
    }
}

extension CollectionView {
    var isRemoved: Bool { state == .removedFromSource }
}

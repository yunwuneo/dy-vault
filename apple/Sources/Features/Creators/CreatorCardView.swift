import DyVaultCore
import SwiftUI

struct CreatorCardView: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let creator: CreatorView
    var showAccount = false

    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private var accountDisplayName: String? {
        guard showAccount else { return nil }
        return workspace.account(creator.accountID)?.displayName ?? creator.accountNickname ?? creator.accountLabel
    }

    private var statusInfo: StatusPresentation {
        CreatorStatusPresentation(creator, job: creator.activeJob(in: workspace.activeJobs)).status
    }

    var body: some View {
        Group {
            if compact {
                compactRowCard
            } else {
                desktopCard
            }
        }
        .contextMenu {
            Button("打开博主", systemImage: "person.crop.rectangle") { workspace.router.openCreator(creator.id) }
            if creator.kind == .online && creator.state == .active && creator.accountArchivedAt == nil {
                Button("增量同步", systemImage: "arrow.trianglehead.2.clockwise") {
                    workspace.triggerCreatorSync(creator, mode: .incremental)
                }
            }
            if creator.kind == .local && creator.state == .active && creator.accountArchivedAt == nil {
                Button("绑定主页", systemImage: "link") { workspace.router.openCreator(creator.id, openBind: true) }
            }
            Button("导入作品", systemImage: "square.and.arrow.down") {
                workspace.router.openImport(preset: .init(accountID: creator.accountID, creatorID: creator.id, creatorName: creator.displayName))
            }.disabled(workspace.writePause != nil || creator.accountArchivedAt != nil)
        }
    }

    private var compactRowCard: some View {
        Button {
            workspace.router.openCreator(creator.id)
        } label: {
            HStack(spacing: 12) {
                CreatorAvatarView(
                    session: workspace.session,
                    source: .archived(path: creator.avatarURL),
                    nickname: creator.nickname,
                    size: 48
                )

                VStack(alignment: .leading, spacing: 4) {
                    Text(creator.displayName)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .lineLimit(1)

                    HStack(spacing: 5) {
                        StatusIndicator(status: statusInfo, pulse: statusInfo.tone == .progress)
                        Text(compactSubtitle)
                            .vaultNumber(.caption)
                            .foregroundStyle(VaultColors.textSecondary)
                            .lineLimit(1)
                    }

                    if creator.unavailableWorks > 0 {
                        Text("\(creator.unavailableWorks.formatted()) 条失效已留存")
                            .vaultNumber(.caption2)
                            .foregroundStyle(VaultColors.preservedText)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                let validThumbs = creator.coverThumbURLs.filter { !$0.isEmpty }
                if !validThumbs.isEmpty {
                    HStack(spacing: 3) {
                        ForEach(Array(validThumbs.prefix(2).enumerated()), id: \.offset) { _, path in
                            AuthenticatedImageView(session: workspace.session, path: path)
                                .frame(width: 38, height: 50)
                                .clipShape(.rect(cornerRadius: 6, style: .continuous))
                                .contentShape(.rect)
                        }
                    }
                    .saturation(creator.state == .unsubscribed ? 0 : 1)
                }

                Image(systemName: "chevron.right")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(VaultColors.textTertiary)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vaultCard(radius: VaultRadius.lg)
            .contentShape(.rect(cornerRadius: VaultRadius.lg, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(creator.displayName)，\(compactSubtitle)")
    }

    private var compactSubtitle: String {
        let countText = if let total = creator.reportedAwemeCount, total > 0 {
            "\(creator.archivedWorks.formatted())/\(total.formatted())"
        } else {
            "\(creator.archivedWorks.formatted()) 条"
        }
        return [statusInfo.title, countText, accountDisplayName].compactMap { $0 }.joined(separator: " · ")
    }

    private var desktopCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { workspace.router.openCreator(creator.id) } label: { collage }
                .buttonStyle(.plain).accessibilityLabel("打开\(creator.displayName)")
            VStack(alignment: .leading, spacing: 9) {
                Button { workspace.router.openCreator(creator.id) } label: {
                    HStack(alignment: .center, spacing: 8) {
                        CreatorAvatarView(session: workspace.session, source: .archived(path: creator.avatarURL),
                                          nickname: creator.nickname, size: 52)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(creator.displayName).font(.headline).lineLimit(2)
                            if let handle = creator.uniqueID, !handle.isEmpty {
                                Text("@\(handle)").font(.caption).foregroundStyle(VaultColors.textSecondary).lineLimit(1)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }.buttonStyle(.plain)
                VaultFlowLayout {
                    CreatorStatusPresentation(creator, job: creator.activeJob(in: workspace.activeJobs)).badge
                    if showAccount, let account = workspace.account(creator.accountID) { VaultAccountBadge(account: account) }
                }
                CreatorCoverageView(creator: creator)
                CreatorActionsView(workspace: workspace, creator: creator)
            }.padding(12)
        }
        .clipped()
        .vaultCard(radius: VaultRadius.lg)
    }

    private var collage: some View {
        Color.clear.aspectRatio(9.0 / 4.0, contentMode: .fit)
            .overlay {
                HStack(spacing: 2) {
                    ForEach(0..<3) { index in
                        let path = index < creator.coverThumbURLs.count ? creator.coverThumbURLs[index] : nil
                        AuthenticatedImageView(session: workspace.session, path: path)
                    }
                }.saturation(creator.state == .unsubscribed ? 0 : 1)
            }
            .overlay(alignment: .topTrailing) {
                if creator.unavailableWorks > 0 {
                    MediaPreservedBadge(title: "\(creator.unavailableWorks.formatted()) 条已留存")
                        .padding(8)
                }
            }
            .clipShape(.rect(topLeadingRadius: VaultRadius.lg, topTrailingRadius: VaultRadius.lg, style: .continuous))
    }
}

import DyVaultCore
import SwiftUI

struct CreatorCardView: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    var showAccount = false

    var body: some View {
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
        .contextMenu {
            Button("打开博主", systemImage: "person.crop.rectangle") { workspace.router.openCreator(creator.id) }
            if creator.kind == .local && creator.state == .active && creator.accountArchivedAt == nil {
                Button("绑定主页", systemImage: "link") { workspace.router.openCreator(creator.id, openBind: true) }
            }
            Button("导入作品", systemImage: "square.and.arrow.down") {
                workspace.router.openImport(preset: .init(accountID: creator.accountID, creatorID: creator.id, creatorName: creator.displayName))
            }.disabled(workspace.writePause != nil || creator.accountArchivedAt != nil)
        }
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

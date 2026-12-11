import DyVaultCore
import SwiftUI

@MainActor
struct CreatorLibraryHeader {
    let workspace: VaultWorkspace
    let creator: CreatorView
    let refresh: () async -> Void

    func content(total: Int64, feedButton: some View) -> some View {
        CreatorDetailHeaderView(workspace: workspace, creator: creator, total: total, feedButton: feedButton)
    }
}

struct CreatorDetailHeaderView<FeedButton: View>: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    let total: Int64
    let feedButton: FeedButton
    @Environment(\.horizontalSizeClass) private var sizeClass
    private var unavailableSelected: Bool { workspace.router.worksFilter(accountID: nil).availability == .unavailable }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if sizeClass != .compact {
                Button("博主", systemImage: "chevron.left") { workspace.router.navigate(.creators) }
                    .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
            }
            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .top, spacing: 12) {
                    CreatorAvatarView(session: workspace.session, source: .archived(path: creator.avatarURL),
                                      nickname: creator.nickname, size: 72)
                    VStack(alignment: .leading, spacing: 5) {
                        Text(creator.displayName).font(.title2.bold())
                        if let handle = creator.uniqueID, !handle.isEmpty { Text("@\(handle)").foregroundStyle(.secondary) }
                        VaultFlowLayout {
                            CreatorStatusPresentation(creator, job: creator.activeJob(in: workspace.activeJobs)).badge
                            if let account = workspace.account(creator.accountID) { VaultAccountBadge(account: account) }
                            else { Text(creator.accountLabel).font(.caption) }
                        }
                    }
                }
                if let signature = creator.signature, !signature.isEmpty {
                    DisclosureGroup("签名") { Text(signature).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
                }
                if let note = creator.note, !note.isEmpty {
                    DisclosureGroup("备注") { Text(note).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
                }
                VaultFlowLayout {
                    Text("\(total.formatted()) 条匹配 · \(creator.totalWorks.formatted()) 条作品")
                    Text("\(creator.localWorks.formatted()) 条本地")
                    if creator.unavailableWorks > 0 {
                        Button("\(creator.unavailableWorks.formatted()) 条失效留存", systemImage: "shield.checkered") {
                            var filter = workspace.router.worksFilter(accountID: nil)
                            filter.availability = filter.availability == .unavailable ? .all : .unavailable
                            workspace.router.updateLibraryFilter(filter)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(VaultColors.preservedText)
                        .padding(.horizontal, 8).padding(.vertical, 4)
                        .background(unavailableSelected ? VaultColors.preservedBg : Color.clear, in: .capsule)
                        .overlay(Capsule(style: .continuous).strokeBorder(
                            unavailableSelected ? VaultColors.preservedBorder : Color.clear))
                        .accessibilityAddTraits(unavailableSelected ? .isSelected : [])
                    }
                }.font(.caption.monospacedDigit())
                CreatorCoverageView(creator: creator)
                VaultFlowLayout {
                    feedButton
                    CreatorActionsView(workspace: workspace, creator: creator, detail: true)
                }
            }.padding(14).vaultCard()
            if creator.state == .unsubscribed {
                VaultNotice("已移出订阅，自动同步已停止，仍可查看已归档作品与媒体。", tone: .neutral, icon: "archivebox")
            }
            if creator.kind == .online, let issue = workspace.creatorAccountIssue(creator.accountID) {
                VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                    Button("处理账号") { workspace.router.openSettings(.account(creator.accountID)) }
                }
            }
            if creator.kind == .local && creator.state == .active && creator.accountArchivedAt == nil {
                VaultNotice(status: .init("绑定抖音主页以同步新作品", .neutral, "link")) {
                    Button("绑定抖音主页") { workspace.router.openCreator(creator.id, openBind: true) }
                }
            }
        }
    }
}

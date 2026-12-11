import DyVaultCore
import SwiftUI

struct CreatorMergePreviewView: View {
    let session: VaultSession
    let source: CreatorView
    var target: CreatorView?
    var resolved: CreatorResolveView?

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            ViewThatFits(in: .horizontal) {
                HStack {
                    sourceCard
                    Image(systemName: "arrow.right").accessibilityHidden(true)
                    targetCard
                }
                VStack(alignment: .leading) {
                    sourceCard
                    Image(systemName: "arrow.down").accessibilityHidden(true)
                    targetCard
                }
            }
            if let count = resolved?.overlapWorksCount {
                let total = resolved?.sourceWorksCount ?? source.totalWorks
                Text("预计归入 \(max(0, total - count).formatted()) 条，去重 \(count.formatted()) 条")
            } else if target != nil {
                Text("预计合并源博主的 \(source.totalWorks.formatted()) 条作品，重复归属将在提交时去重。")
            } else {
                Text("将保留已归档的 \(source.totalWorks.formatted()) 条作品。")
            }
            Text("已归档的媒体文件会保留。").foregroundStyle(.secondary)
        }.font(.callout)
    }

    private var sourceCard: some View {
        identity("源博主", nickname: source.displayName, avatar: .archived(path: source.avatarURL))
    }

    @ViewBuilder private var targetCard: some View {
        if let target {
            identity("目标博主", nickname: target.displayName, avatar: .archived(path: target.avatarURL))
        } else if let resolved {
            identity("待绑定主页", nickname: resolved.nickname, avatar: .externalPreview(url: resolved.avatarPreviewURL))
        }
    }

    private func identity(_ label: String, nickname: String, avatar: CreatorAvatarView.Source) -> some View {
        HStack {
            CreatorAvatarView(session: session, source: avatar, nickname: nickname, size: 40)
            VStack(alignment: .leading, spacing: 3) {
                Text(label).font(.caption).foregroundStyle(.secondary)
                Text(nickname).font(.headline)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(9).vaultCard(radius: VaultRadius.md)
    }
}

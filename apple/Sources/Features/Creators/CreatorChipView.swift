import DyVaultCore
import SwiftUI

struct CreatorChipView: View {
    let session: VaultSession
    let nickname: String
    var avatar: String?
    var isLocal = false
    var works: Int64?

    var body: some View {
        HStack(spacing: 5) {
            CreatorAvatarView(session: session, source: .archived(path: avatar), nickname: nickname, size: 20)
            Text(nickname.isEmpty ? "未命名博主" : nickname).lineLimit(1)
            if isLocal { Text("本地").foregroundStyle(VaultColors.textSecondary) }
            if let works { Text(works.formatted()).monospacedDigit().foregroundStyle(VaultColors.textSecondary) }
        }
        .font(.caption)
        .padding(.vertical, 4).padding(.horizontal, 7)
        .vaultCard(radius: 16)
    }
}

import DyVaultCore
import SwiftUI
#if os(macOS)
import AppKit
#endif

struct CreatorPreviewCardView: View {
    let workspace: VaultWorkspace
    let profile: CreatorProfileView
    var existing: CreatorView?
    var localMatch: CreatorView?
    var stale = false

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .top, spacing: 10) {
                CreatorAvatarView(session: workspace.session, source: .externalPreview(url: profile.avatarPreviewURL),
                                  nickname: profile.nickname, size: 56)
                VStack(alignment: .leading, spacing: 3) {
                    Text(profile.nickname.isEmpty ? "未命名博主" : profile.nickname).font(.headline)
                    if let handle = profile.uniqueID, !handle.isEmpty { Text("@\(handle)").font(.caption) }
                    if let signature = profile.signature, !signature.isEmpty {
                        Text(signature).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                    }
                }
            }
            VaultFlowLayout {
                if let count = profile.awemeCount { Text("\(count.formatted()) 条作品") }
                Button("sec_uid \(shortUID)", systemImage: "document.on.document") {
                    copyWorkText(profile.secUID)
                    workspace.router.notify("已复制 sec_uid")
                }.buttonStyle(.borderless).accessibilityLabel("复制 sec_uid")
                if let existing { StatusBadge(.init("已有 · \(existing.displayName)", .ok, "checkmark.circle")) }
                if let localMatch { StatusBadge(.init("匹配本地 · \(localMatch.displayName)", .neutral, "link")) }
                if profile.isPrivate || profile.isBanned {
                    StatusBadge(.init("主页不可访问", .warn, "exclamationmark.triangle"))
                }
                if stale { StatusBadge(.init("输入已更改，请重新解析", .warn, "clock")) }
            }.font(.caption)
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(12).vaultCard()
        .saturation(stale ? 0 : 1).opacity(stale ? 0.65 : 1)
    }

    private var shortUID: String {
        profile.secUID.count > 16 ? "\(profile.secUID.prefix(8))…\(profile.secUID.suffix(5))" : profile.secUID
    }
}

struct CreatorLinkInputField: View {
    @Binding var text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            TextField("主页链接、分享口令或 sec_uid", text: $text, axis: .vertical)
                .lineLimit(2...4).textFieldStyle(.roundedBorder).settingsSecretInput()
            #if os(iOS)
            PasteButton(payloadType: String.self) { values in
                if let first = values.first { text = first }
            }.labelStyle(.iconOnly).accessibilityLabel("粘贴剪贴板")
            #else
            Button("粘贴剪贴板", systemImage: "clipboard") {
                if let value = NSPasteboard.general.string(forType: .string) { text = value }
            }.buttonStyle(.bordered)
            #endif
        }
    }
}

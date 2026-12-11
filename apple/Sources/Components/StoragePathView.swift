import DyVaultCore
import SwiftUI

struct StoragePathView: View {
    let path: String
    var compact = false
    var wrap = false
    var external = false
    var copyable = false
    var router: VaultRouter? = nil

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if external { Image(systemName: "externaldrive").accessibilityLabel("外部存储") }
            Text(styledPath).font(.caption.monospaced())
                .lineLimit(wrap ? nil : 1).truncationMode(.middle)
                .accessibilityLabel(path).textSelection(.enabled)
            if copyable {
                Button("复制路径", systemImage: "document.on.document") {
                    copyWorkText(path)
                    router?.notify("已复制存储路径")
                }.labelStyle(.vaultIcon).buttonStyle(.borderless)
            }
        }
    }

    private var styledPath: AttributedString {
        let trimmed = String(path.reversed().drop(while: { $0 == "/" }).reversed())
        let normalized = trimmed.isEmpty && path.hasPrefix("/") ? "/" : trimmed
        let value = compact ? StoragePathFormatter.shortPath(normalized) : normalized
        let parts = value.split(separator: "/")
        let tail = parts.suffix(2).joined(separator: "/")
        let prefixCount = value.count - (value.hasSuffix(tail) ? tail.count : 0)
        var prefix = AttributedString(value.prefix(prefixCount))
        prefix.foregroundColor = VaultColors.textSecondary
        var suffix = AttributedString(value.dropFirst(prefixCount))
        suffix.foregroundColor = VaultColors.textPrimary
        return prefix + suffix
    }
}

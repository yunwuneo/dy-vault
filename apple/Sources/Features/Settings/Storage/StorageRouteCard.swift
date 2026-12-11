import SwiftUI

struct StorageRouteCard: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    let source: String
    let target: String
    var compact = false
    var wrap = false
    var targetMeta: String? = nil

    var body: some View {
        ViewThatFits(in: .horizontal) {
            if !typeSize.isAccessibilitySize {
                HStack(alignment: .top, spacing: 14) {
                    path("源路径", source)
                    Image(systemName: "arrow.right").foregroundStyle(VaultColors.textSecondary).accessibilityHidden(true)
                    path("目标路径", target, meta: targetMeta)
                    Spacer(minLength: 0)
                }
            }
            VStack(alignment: .leading, spacing: 8) {
                path("源路径", source, forceWrap: true)
                Image(systemName: "arrow.down").foregroundStyle(VaultColors.textSecondary).accessibilityHidden(true)
                path("目标路径", target, meta: targetMeta, forceWrap: true)
            }
        }
        .padding(compact ? 8 : VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard(radius: VaultRadius.md, fill: VaultColors.surfaceSubtle)
    }

    private func path(_ label: String, _ value: String, meta: String? = nil, forceWrap: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.caption).foregroundStyle(VaultColors.textSecondary)
            StoragePathView(path: value, compact: compact && !forceWrap, wrap: wrap || forceWrap)
            if let meta { Text(meta).font(.caption).foregroundStyle(VaultColors.textSecondary) }
        }
    }
}

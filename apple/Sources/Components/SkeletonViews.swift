import SwiftUI

struct SkeletonBlock: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var height: CGFloat
    var radius: CGFloat = VaultRadius.sm

    var body: some View {
        let block = RoundedRectangle(cornerRadius: radius)
            .fill(VaultColors.surfaceSubtle)
            .frame(height: height)
        Group {
            if reduceMotion {
                block.opacity(0.72)
            } else {
                block.phaseAnimator([0.5, 1.0]) { view, opacity in
                    view.opacity(opacity)
                } animation: { _ in .easeInOut(duration: 1.4) }
            }
        }
        .accessibilityHidden(true)
    }
}

struct DashboardSkeletonCard: View {
    var body: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.lg) {
            SkeletonBlock(height: 18).frame(maxWidth: 144)
            SkeletonBlock(height: 120, radius: VaultRadius.lg)
            SkeletonBlock(height: 12).frame(maxWidth: 208)
        }
        .padding(VaultSpacing.xl)
        .vaultCard()
        .accessibilityHidden(true)
    }
}

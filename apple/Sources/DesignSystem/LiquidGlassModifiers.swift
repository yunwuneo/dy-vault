import SwiftUI

private struct VaultGlassModifier<Outline: InsettableShape>: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let shape: Outline
    let variant: Glass
    let tint: Color?
    let interactive: Bool
    let fallbackFill: Color

    func body(content: Content) -> some View {
        if reduceTransparency {
            content.background(fallbackFill, in: shape)
                .overlay(shape.strokeBorder(VaultColors.borderStrong, lineWidth: 1).allowsHitTesting(false))
        } else {
            content.glassEffect(variant.tint(tint).interactive(interactive), in: shape)
        }
    }
}

struct VaultGlassGroup<Content: View>: View {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    var spacing: CGFloat = 10
    @ViewBuilder var content: Content

    var body: some View {
        if reduceTransparency { content }
        else { GlassEffectContainer(spacing: spacing) { content } }
    }
}

private struct VaultGlassButtonModifier: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let prominent: Bool

    func body(content: Content) -> some View {
        if reduceTransparency {
            content.buttonStyle(SolidGlassButtonStyle(prominent: prominent))
        } else if prominent {
            content.buttonStyle(.glassProminent).tint(VaultColors.accent)
        } else {
            content.buttonStyle(.glass)
        }
    }
}

private struct SolidGlassButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    let prominent: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .fontWeight(.medium)
            .foregroundStyle(prominent ? VaultColors.accentForeground : VaultColors.textPrimary)
            .padding(.horizontal, 12)
            .frame(minHeight: VaultSpacing.hitTarget)
            .background(prominent ? VaultColors.accent : VaultColors.glassPillSolid, in: .capsule)
            .overlay(Capsule().strokeBorder(VaultColors.borderStrong, lineWidth: 1).allowsHitTesting(false))
            .opacity(enabled ? (configuration.isPressed ? 0.76 : 1) : 0.55)
    }
}

extension View {
    func vaultGlass<Outline: InsettableShape>(
        in shape: Outline, variant: Glass = .regular, tint: Color? = nil, interactive: Bool = false,
        fallbackFill: Color = VaultColors.glassPillSolid
    ) -> some View {
        modifier(VaultGlassModifier(shape: shape, variant: variant, tint: tint, interactive: interactive,
                                    fallbackFill: fallbackFill))
    }

    func vaultGlassButton(prominent: Bool = false) -> some View {
        modifier(VaultGlassButtonModifier(prominent: prominent))
    }
}

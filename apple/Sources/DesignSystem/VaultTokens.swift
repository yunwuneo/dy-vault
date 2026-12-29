import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

enum VaultColors {
    static let vaultCanvas = color(0xF5F5F7, 0x000000)
    static let vaultCard = color(0xEFEFF2, 0x161618)
    static let cardHover = color(0xE6E6EB, 0x1E1E22)
    static let surface = color(0xFFFFFF, 0x101012)
    static let surfaceSubtle = color(0xEFEFF2, 0x161618)
    static let surfaceHover = color(0xE6E6EB, 0x1E1E22)
    static let surfaceElevated = color(0xFFFFFF, 0x1C1C20)
    static let mediaStage = Color.black
    static let immersiveCanvas = Color.black
    static let mediaPlaceholder = color(0xE8E8ED, 0x141416)

    static let borderSubtle = color(0x000000, 0xFFFFFF, 0.06, 0.06)
    static let borderDefault = color(0x000000, 0xFFFFFF, 0.09, 0.10)
    static let borderStrong = color(0x000000, 0xFFFFFF, 0.18, 0.18)
    static let textPrimary = color(0x111113, 0xF5F5F7)
    static let textSecondary = color(0x55555C, 0x9A9AA0)
    static let textTertiary = color(0x86868E, 0x636368)
    static let textInverse = color(0xFFFFFF, 0x000000)

    static let ctaFill = color(0x111113, 0xFFFFFF)
    static let ctaForeground = color(0xFFFFFF, 0x000000)
    static let secondaryButtonFill = color(0xEFEFF2, 0x1C1C20)

    static let accent = color(0x0071E3, 0x0A6FE0)
    static let accentHover = color(0x005EC2, 0x085EC0)
    static let accentForeground = Color.white
    static let accentText = color(0x005BB8, 0x66B2FF)
    static let accentSoft = color(0x0071E3, 0x389BFF, 0.10, 0.15)
    static let accentBorder = color(0x0071E3, 0x389BFF, 0.24, 0.32)

    static let okDot = color(0x16856E, 0x2DD4BF)
    static let okText = color(0x14675A, 0x78DCC7)
    static let okBg = color(0x0D9488, 0x2DD4BF, 0.10, 0.13)
    static let okBorder = color(0x0D9488, 0x2DD4BF, 0.26, 0.30)
    static let preservedDot = color(0xD97706, 0xF59E0B)
    static let preservedText = color(0x925406, 0xF2CD82)
    static let preservedBg = color(0xD97706, 0xF59E0B, 0.12, 0.16)
    static let preservedBorder = color(0xD97706, 0xF59E0B, 0.34, 0.36)
    static let progressDot = color(0x0071E3, 0x60A5FA)
    static let progressText = color(0x1756AA, 0x93C5FD)
    static let progressBg = color(0x2563EB, 0x60A5FA, 0.10, 0.14)
    static let progressBorder = color(0x2563EB, 0x60A5FA, 0.26, 0.30)
    static let warnDot = color(0xD97706, 0xF59E0B)
    static let warnText = color(0x8A4B08, 0xF7D497)
    static let warnBg = color(0xDE921A, 0xD97706, 0.13, 0.18)
    static let warnBorder = color(0xDE921A, 0xD97706, 0.38, 0.42)
    static let dangerDot = color(0xD92D20, 0xF97066)
    static let dangerSolid = color(0xD92D20, 0xCF3438)
    static let dangerText = color(0xB42318, 0xFFB4AC)
    static let dangerBg = color(0xE24E46, 0xD92D20, 0.10, 0.18)
    static let dangerBorder = color(0xE24E46, 0xD92D20, 0.32, 0.42)
    static let neutralDot = color(0x687082, 0x7E8696)
    static let neutralText = color(0x4A5260, 0xA6AEB0)
    static let neutralBg = color(0x576981, 0xA4B4CF, 0.10, 0.12)
    static let neutralBorder = color(0x0F172A, 0xFFFFFF, 0.14, 0.12)
    static let codecText = color(0x5B4694, 0xC4B5FD)
    static let codecBg = color(0x6D59AD, 0xA78BFA, 0.10, 0.14)
    static let codecBorder = color(0x6D59AD, 0xA78BFA, 0.26, 0.30)

    static let likeActive = rgba(0xFE2C55)
    static let likeActiveBg = color(0xFE2C55, 0xFE2C55, 0.12, 0.18)
    static let likeActiveBorder = color(0xFE2C55, 0xFE2C55, 0.34, 0.44)
    static let bookmarkActive = rgba(0xFACE15)
    static let bookmarkActiveText = color(0xB47B00, 0xFACE15)
    static let bookmarkActiveBg = color(0xEAB308, 0xFACE15, 0.13, 0.18)
    static let bookmarkActiveBorder = color(0xD97706, 0xFACE15, 0.34, 0.44)

    static let overlayPillBg = rgba(0x0C0E12, 0.72)
    static let overlayPillBorder = Color.white.opacity(0.14)
    static let overlayPillText = rgba(0xF8FAFC)
    static let overlayPreservedBg = rgba(0x1E1506, 0.82)
    static let overlayPreservedBorder = rgba(0xFBBF24, 0.48)
    static let overlayPreservedText = rgba(0xFDE68A)
    static let overlayPreservedIcon = rgba(0xFBBF24)
    static let overlayCodecBorder = rgba(0xC4B5FD, 0.42)
    static let overlayCodecText = rgba(0xDDD6FE)
    static let overlayScrimTop = LinearGradient(colors: [Color.black.opacity(0.36), .clear], startPoint: .top, endPoint: .bottom)
    static let overlayScrimBottom = LinearGradient(colors: [.clear, Color.black.opacity(0.68)], startPoint: .top, endPoint: .bottom)

    static let chartVideo = color(0x0071E3, 0x66B2FF)
    static let chartImage = color(0x8B68D4, 0xB393F0)
    static let chartLive = color(0x137F72, 0x50C6AE)
    static let chartAudio = color(0xD28032, 0xE6A664)
    static let chartCover = color(0xC65D91, 0xE88AB8)
    static let chartOther = color(0x7B879E, 0x8D9AB1)
    static let chartDiscovered = color(0x7DA7D6, 0x517CAB)
    static let chartTrack = color(0x576981, 0xA4B4CF, 0.16, 0.12)

    static let glassCanvasSolid = color(0xF5F5F7, 0x101012)
    static let glassSurfaceSolid = color(0xFFFFFF, 0x141416)
    static let glassElevatedSolid = color(0xFFFFFF, 0x1C1C20)
    static let glassPillSolid = color(0xEFEFF2, 0x1E1E22)
    static let glassPillActiveSolid = color(0xFFFFFF, 0x2C2C30)
    static let decodeCardSolid = rgba(0x141416)

    static func account(_ id: Int64) -> (fill: Color, text: Color) {
        accountPalette[Int(id.magnitude % UInt64(accountPalette.count))]
    }

    private static let accountPalette: [(Color, Color)] = [
        (color(0xE0E6F6, 0x303B57), color(0x34456D, 0xC7D4F6)),
        (color(0xDCEAE5, 0x283E3B), color(0x2B5149, 0xAFD9CE)),
        (color(0xF0E4E6, 0x472F38), color(0x72444C, 0xEAC5CC)),
        (color(0xEEE7DA, 0x423928), color(0x624D26, 0xE6D4AB)),
        (color(0xE8E3F0, 0x393146), color(0x58456E, 0xD9C8EA)),
        (color(0xE1E8ED, 0x2C3B47), color(0x3B5262, 0xBFD6E3)),
    ]

    static func color(_ light: UInt32, _ dark: UInt32, _ lightAlpha: Double = 1, _ darkAlpha: Double = 1) -> Color {
        #if os(iOS)
        Color(uiColor: UIColor { traits in
            let isDark = traits.userInterfaceStyle == .dark
            let (red, green, blue) = components(isDark ? dark : light)
            return UIColor(red: red, green: green, blue: blue, alpha: isDark ? darkAlpha : lightAlpha)
        })
        #elseif os(macOS)
        Color(nsColor: NSColor(name: nil) { appearance in
            let isDark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            let (red, green, blue) = components(isDark ? dark : light)
            return NSColor(srgbRed: red, green: green, blue: blue, alpha: isDark ? darkAlpha : lightAlpha)
        })
        #endif
    }

    private static func rgba(_ hex: UInt32, _ alpha: Double = 1) -> Color {
        let (red, green, blue) = components(hex)
        return Color(red: red, green: green, blue: blue, opacity: alpha)
    }

    private static func components(_ hex: UInt32) -> (Double, Double, Double) {
        (Double((hex >> 16) & 255) / 255, Double((hex >> 8) & 255) / 255, Double(hex & 255) / 255)
    }
}

enum VaultSpacing {
    static let xs: CGFloat = 4
    static let sm: CGFloat = 8
    static let md: CGFloat = 12
    static let lg: CGFloat = 16
    static let xl: CGFloat = 20
    static let xxl: CGFloat = 24
    #if os(iOS)
    static let hitTarget: CGFloat = 44
    #else
    static let hitTarget: CGFloat = 28
    #endif
}

enum VaultRadius {
    static let xs: CGFloat = 6
    static let sm: CGFloat = 8
    static let md: CGFloat = 11
    static let lg: CGFloat = 16
    static let xl: CGFloat = 20
    static let xxl: CGFloat = 24

    static func inset(_ radius: CGFloat, by padding: CGFloat) -> CGFloat { max(xs, radius - padding) }
}

extension View {
    func vaultNumber(_ font: Font = .body) -> some View { self.font(font.monospacedDigit()) }

    func vaultCard(radius: CGFloat = VaultRadius.xl, fill: Color = VaultColors.vaultCard) -> some View {
        modifier(VaultCardSurface(radius: radius, fill: fill))
    }

    func vaultHitTarget() -> some View {
        frame(minWidth: VaultSpacing.hitTarget, minHeight: VaultSpacing.hitTarget)
            .contentShape(Rectangle())
    }
}

struct VaultIconLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        Label {
            configuration.title
        } icon: {
            #if os(iOS)
            configuration.icon.vaultHitTarget()
            #else
            configuration.icon
            #endif
        }
        .labelStyle(.iconOnly)
    }
}

extension LabelStyle where Self == VaultIconLabelStyle {
    static var vaultIcon: Self { .init() }
}

enum VaultMotion {
    static let snap = Animation.spring(response: 0.34, dampingFraction: 0.86)
    static let feedback = Animation.spring(response: 0.26, dampingFraction: 0.78)
    static let sheet = Animation.spring(response: 0.38, dampingFraction: 0.88)
}

private struct VaultCardSurface: ViewModifier {
    @Environment(\.displayScale) private var scale
    @Environment(\.colorSchemeContrast) private var contrast
    let radius: CGFloat
    let fill: Color

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content.background(fill, in: shape)
            .overlay(shape.strokeBorder(contrast == .increased ? VaultColors.borderStrong : VaultColors.borderDefault,
                                        lineWidth: 1 / scale).allowsHitTesting(false))
    }
}

enum VaultFormat {
    static func bytes(_ value: Int64) -> String {
        ByteCountFormatter.string(fromByteCount: value, countStyle: .binary)
    }

    static func ratio(_ part: Int64, _ total: Int64) -> Double {
        guard total > 0 else { return 0 }
        return min(1, max(0, Double(part) / Double(total)))
    }

    static func badge(_ count: Int64) -> String? {
        guard count > 0 else { return nil }
        return count > 99 ? "99+" : count.formatted()
    }
}

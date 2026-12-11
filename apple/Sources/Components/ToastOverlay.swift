import SwiftUI
#if os(iOS)
import UIKit
#endif

struct ToastOverlay: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    let router: VaultRouter

    var body: some View {
        if let toast = router.toast {
            Button {
                dismiss(toast.id)
            } label: {
                Label(toast.message, systemImage: icon(toast.tone))
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(VaultColors.textPrimary)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .vaultHitTarget()
                    .vaultGlass(in: Capsule(), tint: tint(toast.tone), interactive: true,
                                fallbackFill: VaultColors.glassElevatedSolid)
            }
            .buttonStyle(.plain)
            .accessibilityHint("关闭提示")
            .padding(.top, horizontalSizeClass == .compact ? 8 : 0)
            .padding(16)
            .simultaneousGesture(DragGesture(minimumDistance: 24).onEnded { value in
                if abs(value.translation.width) > 26 || abs(value.translation.height) > 26 { dismiss(toast.id) }
            })
            .id(toast.id)
            .transition(.opacity)
            .task(id: toast.id) {
                #if os(iOS)
                let feedback: UINotificationFeedbackGenerator.FeedbackType = switch toast.tone {
                case .danger: .error
                case .warn: .warning
                default: .success
                }
                UINotificationFeedbackGenerator().notificationOccurred(feedback)
                #endif
                AccessibilityNotification.Announcement(toast.message).post()
                do { try await Task.sleep(for: .seconds(4.8)) } catch { return }
                dismiss(toast.id)
            }
        }
    }

    private func dismiss(_ id: UUID) {
        guard router.toast?.id == id else { return }
        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) { router.toast = nil }
    }

    private func icon(_ tone: StatusTone) -> String {
        switch tone {
        case .danger: "xmark.octagon.fill"
        case .warn: "exclamationmark.triangle.fill"
        default: "checkmark.circle.fill"
        }
    }

    private func tint(_ tone: StatusTone) -> Color? {
        switch tone {
        case .danger: VaultColors.dangerSolid.opacity(0.30)
        case .warn: VaultColors.warnDot.opacity(0.24)
        default: nil
        }
    }
}

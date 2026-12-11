import SwiftUI

struct VaultEmptyState<Actions: View>: View {
    let title: String
    let icon: String
    var description: String? = nil
    var tone: StatusTone = .progress
    @ViewBuilder var actions: Actions

    var body: some View {
        ContentUnavailableView {
            VStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.title2.weight(.medium))
                    .foregroundStyle(tone.text)
                    .frame(width: 48, height: 48)
                    .background(tone.fill, in: .rect(cornerRadius: VaultRadius.md))
                    .accessibilityHidden(true)
                Text(title)
            }
        } description: {
            if let description { Text(description) }
        } actions: {
            actions
        }
    }
}

extension VaultEmptyState where Actions == EmptyView {
    init(title: String, icon: String, description: String? = nil, tone: StatusTone = .progress) {
        self.init(title: title, icon: icon, description: description, tone: tone) { EmptyView() }
    }
}

struct VaultNotice<Actions: View>: View {
    let status: StatusPresentation
    var message: String? = nil
    @ViewBuilder var actions: Actions

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(status.title, systemImage: status.icon)
                .font(.subheadline.weight(.semibold))
            if let message {
                Text(message).font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            actions
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(VaultSpacing.md)
        .foregroundStyle(status.tone.text)
        .background(status.tone.fill, in: .rect(cornerRadius: VaultRadius.md))
        .overlay(RoundedRectangle(cornerRadius: VaultRadius.md)
            .strokeBorder(status.tone.border, lineWidth: 1).allowsHitTesting(false))
    }
}

extension VaultNotice where Actions == EmptyView {
    init(_ title: String, tone: StatusTone = .danger, icon: String = "exclamationmark.circle", message: String? = nil) {
        self.init(status: .init(title, tone, icon), message: message) { EmptyView() }
    }
}

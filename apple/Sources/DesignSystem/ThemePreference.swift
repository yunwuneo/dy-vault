import SwiftUI

enum ThemePreference: String, CaseIterable, Identifiable {
    case system, light, dark

    static let storageKey = "dy_vault_theme"
    static let defaultValue: ThemePreference = .dark
    var id: Self { self }

    var colorScheme: ColorScheme? {
        switch self {
        case .system: nil
        case .light: .light
        case .dark: .dark
        }
    }

    var title: String {
        switch self {
        case .system: "跟随系统"
        case .light: "浅色"
        case .dark: "深色"
        }
    }

    var icon: String {
        switch self {
        case .system: "desktopcomputer"
        case .light: "sun.max"
        case .dark: "moon"
        }
    }
}

struct VaultThemePicker: View {
    @AppStorage(ThemePreference.storageKey) private var theme = ThemePreference.defaultValue
    var compact = false

    var body: some View {
        if compact {
            Picker("外观", selection: $theme) {
                ForEach(ThemePreference.allCases) { value in
                    Image(systemName: value.icon).accessibilityLabel(value.title).tag(value)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
        } else {
            Menu {
                Picker("外观", selection: $theme) {
                    ForEach(ThemePreference.allCases) { value in
                        Label(value.title, systemImage: value.icon).tag(value)
                    }
                }
            } label: {
                Image(systemName: theme.icon).vaultHitTarget()
            }
            .accessibilityLabel("外观")
        }
    }
}

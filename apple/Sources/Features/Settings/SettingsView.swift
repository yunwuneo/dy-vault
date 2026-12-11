import DyVaultCore
import SwiftUI

enum SettingsSection: String, CaseIterable, Hashable {
    case accounts = "账号管理"
    case notifications = "告警推送"
    case storage = "存储与迁移"
    case downloads = "同步与下载"
    case security = "访问安全"
    case preferences = "外观与服务器"

    var icon: String {
        switch self {
        case .accounts: "person.crop.circle"
        case .notifications: "bell.badge"
        case .storage: "externaldrive"
        case .downloads: "arrow.down.circle"
        case .security: "lock.shield"
        case .preferences: "gearshape"
        }
    }
}

struct SettingsView: View {
    let workspace: VaultWorkspace
    let logout: () -> Void

    @State private var selected = SettingsSection.accounts
    @State private var accountRoute: SettingsRoute?
    private var router: VaultRouter { workspace.router }

    var body: some View {
        VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                sectionPicker.pickerStyle(.segmented)
                sectionPicker.pickerStyle(.menu)
            }
            .frame(maxWidth: 960)
            .padding()
            SettingsSectionContent(workspace: workspace, section: selected, route: $accountRoute,
                                   request: router.settingsRequest, logout: logout)
        }
        .onChange(of: router.settingsRequest, initial: true) {
            guard let route = router.settingsRoute else { return }
            selected = route.section
            accountRoute = selected == .accounts || selected == .storage ? route : nil
            router.settingsRoute = nil
        }
    }

    private var sectionPicker: some View {
        Picker("设置分区", selection: $selected) {
            ForEach(SettingsSection.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }
    }
}

struct SettingsSectionContent: View {
    let workspace: VaultWorkspace
    let section: SettingsSection
    @Binding var route: SettingsRoute?
    let request: Int
    let logout: () -> Void

    var body: some View {
        switch section {
        case .accounts: AccountsSection(workspace: workspace, route: $route)
        case .notifications: NotificationsSection(workspace: workspace)
        case .storage: StorageSettingsSection(workspace: workspace, anchor: route.storageAnchor, request: request)
        case .downloads: DownloadSettingsSection(workspace: workspace)
        case .security: SecuritySettingsSection(workspace: workspace, logout: logout)
        case .preferences: AppPreferencesSection(workspace: workspace)
        }
    }
}

extension SettingsRoute {
    var section: SettingsSection {
        switch self {
        case .account, .credentials, .newAccount: .accounts
        case .storage: .storage
        case .section(let section): section
        }
    }
}

extension View {
    func settingsSecretInput() -> some View {
        self.privacySensitive().autocorrectionDisabled()
        #if os(iOS)
            .textInputAutocapitalization(.never)
        #endif
    }
}

extension Optional where Wrapped == SettingsRoute {
    var storageAnchor: StorageSettingsAnchor {
        if case .storage(let anchor) = self { return anchor }
        return .overview
    }
}

import DyVaultCore
import SwiftUI

struct SecuritySettingsSection: View {
    let workspace: VaultWorkspace
    let logout: () -> Void
    @State private var keys: [ApiKeyView]?
    @State private var issue: String?
    @State private var creating = false
    @State private var revoke: ApiKeyView?
    @State private var busy = false

    private var capabilities: ServerCapabilities { workspace.session.capabilities }
    private var local: Bool { workspace.session.authView?.authMode == .local }

    var body: some View {
        Form {
            GlobalBannersView(workspace: workspace).listRow
            if local {
                Section("访问安全") {
                    LabeledContent("访问模式", value: "本机免登录")
                    DisclosureGroup("启用管理员密码") {
                        Text("将服务器访问模式设为密码保护，并配置管理员密码或密码哈希。")
                        Text("DY_VAULT_AUTH_MODE=password\nDY_VAULT_ADMIN_PASSWORD_HASH\nDY_VAULT_ADMIN_PASSWORD")
                            .font(.caption.monospaced()).textSelection(.enabled)
                    }
                }
            } else {
                Section("访问安全") {
                    if capabilities.isBearerReadOnlyAdmin {
                        VaultNotice(status: .init("API Key 连接只能查看密钥元信息。", .warn, "lock"),
                                    message: "创建与吊销需要管理员密码会话。") {
                            Button("切换密码登录", systemImage: "key", action: workspace.router.openPasswordLogin)
                        }
                    }
                    if capabilities.canLogoutSession || capabilities.isBearerReadOnlyAdmin {
                        Button(capabilities.isBearerReadOnlyAdmin ? "断开此 API Key 连接" : "退出登录",
                               systemImage: "rectangle.portrait.and.arrow.right", role: .destructive, action: logout)
                    }
                }
                if capabilities.canViewApiKeys {
                    Section("API Key") {
                        Button("创建 API Key", systemImage: "plus") { creating = true }
                            .disabled(!capabilities.canManageApiKeys || busy)
                        if let keys {
                            if keys.isEmpty { Text("尚未创建 API Key").foregroundStyle(VaultColors.textSecondary) }
                            ForEach(keys) { keyRow($0) }
                        } else if issue == nil { ProgressView("正在载入密钥列表…") }
                        if let issue {
                            VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                                Button("刷新密钥列表") { Task { await load() } }
                            }
                        }
                    }
                }
            }
        }
        .formStyle(.grouped)
        .task(id: capabilities.canViewApiKeys) { await load() }
        .refreshable { await load() }
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            creating = false
            revoke = nil
        }
        .sheet(isPresented: $creating, onDismiss: { Task { await load() } }) {
            OneTimeApiKeySheet(workspace: workspace)
        }
        .confirmationDialog("吊销 API Key？", isPresented: Binding(
            get: { revoke != nil }, set: { if !$0 { revoke = nil } }
        ), titleVisibility: .visible, presenting: revoke) { key in
            Button("吊销", role: .destructive) { revokeKey(key.id) }
            Button("取消", role: .cancel) {}
        } message: { key in
            Text("「\(key.name)」将立即失效，此操作无法撤销。")
        }
    }

    private func keyRow(_ key: ApiKeyView) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(key.name).fontWeight(.medium)
                Spacer()
                StatusBadge(key.revokedAt == nil ? .init("有效", .ok, "checkmark.circle") :
                                .init("已吊销", .neutral, "slash.circle"))
            }
            Text(key.keyPrefix + "••••").font(.caption.monospaced())
            Text(key.lastUsedAt.map { "最近使用 \($0.formatted(.relative(presentation: .named)))" } ?? "尚未使用")
                .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            if key.revokedAt == nil {
                Button("吊销", systemImage: "key.slash", role: .destructive) { revoke = key }
                    .disabled(!capabilities.canManageApiKeys || busy)
            }
        }.padding(.vertical, 4)
    }

    private func load() async {
        guard capabilities.canViewApiKeys else { keys = nil; return }
        do {
            let result = try await workspace.session.api.apiKeys()
            if !Task.isCancelled && capabilities.canViewApiKeys { keys = result; issue = nil }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
    }

    private func revokeKey(_ id: RecordID) {
        guard capabilities.canManageApiKeys, !busy else { return }
        busy = true
        issue = nil
        Task {
            defer { busy = false }
            do {
                try await workspace.session.api.revokeAPIKey(id)
                workspace.router.notify("API Key 已吊销")
                await load()
            } catch {
                issue = vaultErrorMessage(error)
            }
        }
    }
}

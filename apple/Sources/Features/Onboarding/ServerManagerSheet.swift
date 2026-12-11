import DyVaultCore
import SwiftUI

struct ServerManagerSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var editor: Editor?
    @State private var removal: ServerProfile?
    @State private var busy = false
    @State private var error: String?

    let app: VaultAppState
    let router: VaultRouter

    private struct Editor: Hashable {
        let id = UUID()
        let profile: ServerProfile?
        var initialAuthMethod: AuthMethod?

        static func == (lhs: Self, rhs: Self) -> Bool { lhs.id == rhs.id }
        func hash(into hasher: inout Hasher) { hasher.combine(id) }
    }

    private var profiles: [ServerProfile] {
        app.registry.profiles.sorted { ($0.lastConnectedAt ?? $0.createdAt) > ($1.lastConnectedAt ?? $1.createdAt) }
    }

    var body: some View {
        NavigationStack {
            List {
                if let error { VaultNotice(error) }
                ForEach(profiles) { profile in
                    HStack(spacing: VaultSpacing.md) {
                        Button {
                            switchTo(profile)
                        } label: {
                            row(profile)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        Menu("服务器操作", systemImage: "ellipsis.circle") {
                            Button("编辑", systemImage: "pencil") { editor = .init(profile: profile) }
                            Button("移除", systemImage: "trash", role: .destructive) { removal = profile }
                        }
                        .labelStyle(.vaultIcon)
                    }
                    .contextMenu {
                        Button("编辑", systemImage: "pencil") { editor = .init(profile: profile) }
                        Button("移除", systemImage: "trash", role: .destructive) { removal = profile }
                    }
                    #if os(iOS)
                    .swipeActions(allowsFullSwipe: false) {
                        Button("编辑", systemImage: "pencil") { editor = .init(profile: profile) }
                        Button("移除", systemImage: "trash", role: .destructive) { removal = profile }
                    }
                    #endif
                }
                if profiles.isEmpty {
                    VaultEmptyState(title: "尚未添加服务器", icon: "server.rack")
                }
            }
            .disabled(busy || app.isUpdating)
            .navigationTitle("服务器")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("完成") { dismiss() }.disabled(busy)
                }
                ToolbarItem(placement: .primaryAction) {
                    Button("添加服务器", systemImage: "plus") { editor = .init(profile: nil) }
                        .disabled(busy || app.isUpdating)
                }
            }
            .navigationDestination(item: $editor) { editor in
                OnboardingConnectView(app: app, profile: editor.profile, embedded: true,
                                      initialAuthMethod: editor.initialAuthMethod, onConnected: { dismiss() })
                    .navigationTitle(editor.profile == nil ? "添加服务器" : "编辑服务器")
            }
        }
        .onAppear {
            if router.passwordLoginRequested, let profile = app.session?.profile {
                router.passwordLoginRequested = false
                editor = .init(profile: profile, initialAuthMethod: .sessionCookie)
            }
        }
        .interactiveDismissDisabled(busy || app.isUpdating)
        .alert("移除服务器？", isPresented: Binding(
            get: { removal != nil },
            set: { if !$0 { removal = nil } }
        ), presenting: removal) { profile in
            Button("移除", role: .destructive) { remove(profile) }
            Button("取消", role: .cancel) {}
        } message: { profile in
            Text("移除「\(profile.name)」将清除本机保存的登录凭据与封面缓存。服务器上的归档数据会保留。")
        }
        #if os(macOS)
        .frame(minWidth: 490, minHeight: 550)
        #endif
    }

    private func row(_ profile: ServerProfile) -> some View {
        let active = app.registry.activeServerID == profile.id
        let online = active && app.session?.authState == .authenticated
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Image(systemName: "server.rack").foregroundStyle(VaultColors.accentText)
                Text(profile.name).font(.headline)
                Spacer()
                if active {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundStyle(VaultColors.accentText)
                        .accessibilityLabel("当前服务器")
                }
            }
            Text(profile.baseURL.absoluteString)
                .font(.caption.monospaced()).foregroundStyle(VaultColors.textSecondary)
                .lineLimit(1).truncationMode(.middle)
            HStack {
                StatusBadge(.init(profile.authMethod.title, .neutral, profile.authMethod == .local ? "lock.open" : "lock"))
                if let version = (active ? app.session?.health?.version : nil) ?? profile.lastKnownServerVersion {
                    Text("v\(version)").font(.caption.monospaced())
                }
                Spacer()
                if online {
                    Label("在线", systemImage: "checkmark.circle.fill").foregroundStyle(VaultColors.okText)
                } else if let last = profile.lastConnectedAt {
                    Text("上次连接 \(last.formatted(.relative(presentation: .named)))")
                }
            }.font(.caption).foregroundStyle(VaultColors.textSecondary)
        }
        .padding(.vertical, 6)
    }

    private func switchTo(_ profile: ServerProfile) {
        guard app.registry.activeServerID != profile.id else { dismiss(); return }
        router.allowLeavingImport(serverChange: true) {
            run {
                do {
                    try await app.select(profile.id)
                    dismiss()
                } catch DyVaultError.missingSavedCredential {
                    editor = .init(profile: profile)
                }
            }
        }
    }

    private func remove(_ profile: ServerProfile) {
        let active = profile.id == app.registry.activeServerID
        let operation = {
            run {
                try await app.deleteServer(profile.id)
                if active || app.registry.profiles.isEmpty { dismiss() }
            }
        }
        if active { router.allowLeavingImport(serverChange: true, operation) }
        else { operation() }
    }

    private func run(_ operation: @escaping () async throws -> Void) {
        guard !busy else { return }
        busy = true
        error = nil
        Task {
            defer { busy = false }
            do { try await operation() }
            catch { self.error = vaultErrorMessage(error) }
        }
    }
}

import DyVaultCore
import SwiftUI
#if os(macOS)
import AppKit
#endif

struct OnboardingConnectView: View {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.dismiss) private var dismiss
    @FocusState private var credentialFocused: Bool
    @State private var address: String
    @State private var name: String
    @State private var allowPublicHTTP: Bool
    @State private var credential = ""
    @State private var showCredential = false
    @State private var method: AuthMethod
    @State private var probe: ServerProbe?
    @State private var issue: ConnectionIssue?
    @State private var retryAfter: Date?
    @State private var task: Task<Void, Never>?
    @State private var connecting = false
    @State private var didStripAPI = false

    let app: VaultAppState
    let profile: ServerProfile?
    var embedded: Bool
    var reauthenticating: Bool
    var canManageServers: Bool
    var onManageServers: () -> Void
    var onConnected: () -> Void

    init(app: VaultAppState, profile: ServerProfile? = nil, embedded: Bool = false, reauthenticating: Bool = false,
         canManageServers: Bool = false, initialAuthMethod: AuthMethod? = nil,
         onManageServers: @escaping () -> Void = {},
         onConnected: @escaping () -> Void = {}) {
        self.app = app
        self.profile = profile
        self.embedded = embedded
        self.reauthenticating = reauthenticating
        self.canManageServers = canManageServers
        self.onManageServers = onManageServers
        self.onConnected = onConnected
        _address = State(initialValue: profile?.baseURL.absoluteString ?? "")
        _name = State(initialValue: profile?.name ?? "")
        _allowPublicHTTP = State(initialValue: profile?.allowInsecurePublicHTTP ?? false)
        _method = State(initialValue: initialAuthMethod ?? (profile?.authMethod == .apiKey ? .apiKey : .sessionCookie))
    }

    var body: some View {
        ScrollView {
            VStack(spacing: VaultSpacing.lg) {
                VStack(alignment: .leading, spacing: VaultSpacing.lg) {
                    brand
                    VStack(alignment: .leading, spacing: VaultSpacing.sm) {
                        Text("服务器地址").font(.subheadline.weight(.medium))
                        TextField("https://vault.example.com", text: $address)
                            .textContentType(.URL)
                            #if os(iOS)
                            .keyboardType(.URL).textInputAutocapitalization(.never)
                            #endif
                            .autocorrectionDisabled()
                            .textFieldStyle(.roundedBorder)
                            .onSubmit(detect)
                            .accessibilityLabel("服务器地址")

                        if needsScheme { Text("请输入包含 https:// 或 http:// 的完整地址。").font(.caption) }
                        if !address.isEmpty && !needsScheme && !requiresPublicHTTPConsent && normalizedAddress == nil {
                            Text("服务器地址无效。请检查协议、主机名和端口。")
                                .font(.caption).foregroundStyle(VaultColors.dangerText)
                        }
                        if didStripAPI { Text("已移除地址末尾的 /api/v1。").font(.caption) }
                        if requiresPublicHTTPConsent {
                            Toggle("允许此公网地址使用明文 HTTP", isOn: $allowPublicHTTP)
                                .font(.subheadline)
                        }
                        if normalizedAddress?.httpScope == .privateOrLocal || normalizedAddress?.httpScope == .publicNetwork {
                            Text("当前为明文 HTTP。建议仅在受信任的局域网或 VPN 中使用。")
                                .font(.caption).foregroundStyle(VaultColors.warnText)
                        }

                        Text("备注名称（可选）").font(.subheadline.weight(.medium)).padding(.top, 4)
                        TextField("家中 NAS", text: $name).textFieldStyle(.roundedBorder)
                            .accessibilityLabel("备注名称")
                    }
                    .disabled(connecting)

                    if let probe {
                        StatusBadge(.init("服务在线 · v\(probe.health.version) · \(probe.health.authMode == .local ? "免登录模式" : "口令保护模式")",
                                          .ok, "checkmark.circle.fill"))
                        authentication(probe)
                    } else {
                        Button(action: detect) {
                            if task != nil { ProgressView().controlSize(.small).accessibilityLabel("正在检测服务器") }
                            else { Text("检测服务器") }
                        }
                        .frame(maxWidth: .infinity)
                        .buttonStyle(.borderedProminent)
                        .disabled(normalizedAddress == nil || task != nil)
                    }

                    if let profile, embedded,
                       normalizedAddress?.baseURL == profile.baseURL,
                       !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                       name.trimmingCharacters(in: .whitespacesAndNewlines) != profile.name {
                        Button("仅保存备注") { saveName(for: profile) }.disabled(connecting)
                    }

                    if let issue {
                        VaultNotice(status: .init(issue.title, .danger, "exclamationmark.circle")) {
                            if let detail = issue.detail {
                                DisclosureGroup("详情") { Text(detail).font(.caption).textSelection(.enabled) }
                            }
                        }
                    }
                    if canManageServers {
                        Button("管理服务器", systemImage: "server.rack", action: onManageServers)
                            .disabled(connecting)
                    }
                }
                .padding(VaultSpacing.xxl)
                .vaultCard(radius: VaultRadius.xxl, fill: VaultColors.surfaceElevated)
                .frame(maxWidth: 440)
                Text("dy-vault · v\(Bundle.main.vaultVersion)")
                    .font(.caption.monospaced())
                    .foregroundStyle(VaultColors.textTertiary)
            }
            .frame(maxWidth: .infinity)
            .padding(VaultSpacing.lg)
            .padding(.vertical, embedded ? 0 : VaultSpacing.xxl)
        }
        .defaultScrollAnchor(.center, for: .alignment)
        .background {
            VaultColors.vaultCanvas.ignoresSafeArea()
            if !reduceTransparency && !embedded {
                ZStack {
                    RadialGradient(colors: [VaultColors.chartVideo.opacity(0.20), .clear], center: .topLeading, startRadius: 0, endRadius: 500)
                    RadialGradient(colors: [VaultColors.chartImage.opacity(0.16), .clear], center: .topTrailing, startRadius: 0, endRadius: 400)
                    RadialGradient(colors: [VaultColors.chartLive.opacity(0.13), .clear], center: .bottom, startRadius: 0, endRadius: 520)
                }.ignoresSafeArea()
            }
        }
        .overlay(alignment: .topTrailing) {
            if !embedded {
                VaultThemePicker()
                    .vaultGlass(in: Capsule(), interactive: true)
                    .padding()
            }
        }
        .onChange(of: address) { old, new in
            if validatedAddress(old) != validatedAddress(new) {
                didStripAPI = false
                resetProbe()
            }
        }
        .onChange(of: allowPublicHTTP) { resetProbe() }
        .onChange(of: method) { clearCredential(); issue = nil }
        .onDisappear {
            task?.cancel()
            clearCredential()
        }
        .task {
            if profile != nil && task == nil { detect() }
        }
        .interactiveDismissDisabled(connecting)
    }

    private var brand: some View {
        VStack(spacing: VaultSpacing.sm) {
            Image(systemName: "shield.checkered")
                .font(.system(size: 26, weight: .medium))
                .foregroundStyle(VaultColors.accentText)
                .frame(width: 56, height: 56)
                .background(VaultColors.accentSoft, in: .rect(cornerRadius: VaultRadius.lg))
                .accessibilityHidden(true)
            Text(reauthenticating ? "重新验证服务器连接" : "dy-vault")
                .font(.title.weight(.semibold))
                .accessibilityAddTraits(.isHeader)
            Text(reauthenticating ? "验证后继续浏览当前档案。" : "个人抖音归档库")
                .font(.subheadline).foregroundStyle(VaultColors.textSecondary)
        }
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder
    private func authentication(_ probe: ServerProbe) -> some View {
        if let profile, (profile.authMethod == .local) != (probe.health.authMode == .local) {
            VaultNotice("服务器登录方式已更新", tone: .warn, icon: "lock.rotation",
                        message: probe.health.authMode == .local ? "可使用免登录模式重新连接。" : "请选择管理员密码或 API Key 重新连接。")
        }
        if probe.health.authMode == .local {
            Text("当前服务器已启用免登录模式。")
                .font(.subheadline)
            if probe.nonLoopbackWarning {
                VaultNotice("免登录模式检测到非本机访问", tone: .warn, icon: "shield.slash",
                            message: "通过局域网或反向代理访问时，请启用管理员口令。")
            }
        } else {
            Picker("验证方式", selection: $method) {
                Text("管理员密码登录").tag(AuthMethod.sessionCookie)
                Text("API Key 连接").tag(AuthMethod.apiKey)
            }
            .pickerStyle(.segmented).labelsHidden()
            .disabled(connecting)

            HStack(spacing: VaultSpacing.xs) {
                Group {
                    if showCredential {
                        TextField(method == .apiKey ? "dyv_…" : "管理员口令", text: $credential)
                    } else {
                        SecureField(method == .apiKey ? "dyv_…" : "管理员口令", text: $credential)
                    }
                }
                .accessibilityLabel(method == .apiKey ? "API Key" : "管理员口令")
                .focused($credentialFocused)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
                #if os(iOS)
                .textInputAutocapitalization(.never)
                #endif
                .onSubmit { connect(probe) }

                Button {
                    showCredential.toggle()
                    credentialFocused = true
                } label: {
                    Image(systemName: showCredential ? "eye.slash" : "eye").vaultHitTarget()
                }
                .buttonStyle(.plain)
                .accessibilityLabel(showCredential ? "隐藏凭据" : "显示凭据")
                if method == .apiKey {
                    #if os(iOS)
                    PasteButton(payloadType: String.self) { strings in credential = strings.first ?? "" }
                        .labelStyle(.vaultIcon)
                        .accessibilityLabel("粘贴 API Key")
                    #else
                    Button("粘贴", systemImage: "document.on.clipboard") {
                        credential = NSPasteboard.general.string(forType: .string) ?? ""
                    }.labelStyle(.vaultIcon)
                    #endif
                }
            }
            .disabled(connecting)
            .privacySensitive()
            if method == .apiKey {
                VaultNotice("API Key 权限", tone: .warn, icon: "lock",
                            message: "可浏览、归档、导入和同步。外部告警通道与 API Key 管理仅支持查看。")
            } else {
                Text("支持全部管理能力，包括告警推送通道与 API Key 管理。")
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
                DisclosureGroup("忘记口令？") {
                    Text("请在部署配置中更新 DY_VAULT_ADMIN_PASSWORD_HASH，然后重建容器。")
                        .font(.caption)
                }.font(.subheadline)
            }
        }

        TimelineView(.periodic(from: .now, by: 1)) { context in
            let waiting = retryAfter.map { max(0, Int(ceil($0.timeIntervalSince(context.date)))) } ?? 0
            Button {
                connect(probe)
            } label: {
                Group {
                    if connecting { ProgressView().controlSize(.small).accessibilityLabel("正在连接") }
                    else if waiting > 0 { Text("\(waiting) 秒后重试") }
                    else { Text(probe.health.authMode == .local ? "进入档案库" : method == .apiKey ? "验证并连接" : "登录") }
                }
                .frame(maxWidth: .infinity)
                .vaultHitTarget()
            }
            .buttonStyle(.borderedProminent)
            .disabled(!canConnect(probe) || waiting > 0)
            .keyboardShortcut(.return, modifiers: .command)
        }
    }

    private var needsScheme: Bool {
        let value = cleanAddress(address)
        return !value.isEmpty && !value.contains("://")
    }

    private var requiresPublicHTTPConsent: Bool {
        do { _ = try ServerURLValidator.normalize(cleanAddress(address)); return false }
        catch DyVaultError.insecurePublicHTTPBlocked { return true }
        catch { return false }
    }

    private var normalizedAddress: ValidatedServerURL? {
        validatedAddress(address)
    }

    private func validatedAddress(_ value: String) -> ValidatedServerURL? {
        try? ServerURLValidator.normalize(cleanAddress(value), allowInsecurePublicHTTP: allowPublicHTTP)
    }

    private func cleanAddress(_ input: String) -> String {
        var value = input.trimmingCharacters(in: .whitespacesAndNewlines)
        while value.hasSuffix("/") { value.removeLast() }
        if value.hasSuffix("/api/v1") { value.removeLast("/api/v1".count) }
        return value
    }

    private func detect() {
        guard let normalizedAddress, !connecting else { return }
        task?.cancel()
        let entered = address.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: #"/+$"#, with: "", options: .regularExpression)
        didStripAPI = entered.hasSuffix("/api/v1")
        address = normalizedAddress.baseURL.absoluteString
        probe = nil
        issue = nil
        task = Task {
            do {
                let value = try await ServerConnection.probe(normalizedAddress)
                try Task.checkCancellation()
                probe = value
            } catch {
                guard !Task.isCancelled else { return }
                issue = .init(error, probe: true, method: method)
            }
            task = nil
        }
    }

    private func canConnect(_ probe: ServerProbe) -> Bool {
        guard task == nil else { return false }
        return probe.health.authMode == .local || (!credential.isEmpty && credential.unicodeScalars.count <= 4096)
    }

    private func connect(_ probe: ServerProbe) {
        guard canConnect(probe), retryAfter.map({ $0 <= .now }) ?? true else { return }
        let authMethod = probe.health.authMode == .local ? .local : method
        let secret = authMethod == .apiKey ? credential.trimmingCharacters(in: .whitespacesAndNewlines) : credential
        clearCredential()
        connecting = true
        issue = nil
        task = Task {
            defer { connecting = false; task = nil }
            do {
                let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
                let fallbackName = probe.address.origin.headerValue.components(separatedBy: "://").last ?? probe.address.origin.host
                var updated: ServerProfile
                if var existing = profile {
                    existing.name = title.isEmpty ? fallbackName : title
                    existing.baseURL = probe.address.baseURL
                    existing.authMethod = authMethod
                    existing.allowInsecurePublicHTTP = probe.address.httpScope == .publicNetwork
                    updated = existing
                } else {
                    updated = try ServerProfile(name: title.isEmpty ? fallbackName : title, address: probe.address.baseURL.absoluteString,
                                                authMethod: authMethod, allowInsecurePublicHTTP: probe.address.httpScope == .publicNetwork)
                }
                updated.lastKnownServerVersion = probe.health.version
                updated.lastKnownAuthMode = probe.health.authMode
                updated.apiKeyPrefixHint = authMethod == .apiKey ? String(secret.prefix(8)) : nil
                updated.sessionExpiresAtHint = nil
                try await ServerConnection.connect(updated, credential: secret, app: app)
                onConnected()
            } catch {
                guard !Task.isCancelled else { return }
                let failure = ConnectionIssue(error, probe: false, method: authMethod)
                issue = failure
                if let seconds = failure.retryAfter { retryAfter = Date().addingTimeInterval(min(3600, max(1, seconds))) }
                credentialFocused = authMethod != .local
            }
        }
    }

    private func resetProbe() {
        guard !connecting else { return }
        task?.cancel()
        task = nil
        probe = nil
        issue = nil
        retryAfter = nil
        clearCredential()
    }

    private func saveName(for profile: ServerProfile) {
        var updated = profile
        updated.name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        connecting = true
        Task {
            defer { connecting = false }
            do { try await app.saveProfile(updated); onConnected() }
            catch { issue = .init(error, probe: true, method: method) }
        }
    }

    private func clearCredential() {
        credential = ""
        showCredential = false
    }
}

extension Bundle {
    var vaultVersion: String { object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.1.0" }
}

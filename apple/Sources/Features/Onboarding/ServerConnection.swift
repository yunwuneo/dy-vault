import DyVaultCore
import Foundation

struct ServerProbe: Sendable {
    let address: ValidatedServerURL
    let health: Health
    let nonLoopbackWarning: Bool
}

enum ServerConnection {
    static func probe(_ address: ValidatedServerURL) async throws -> ServerProbe {
        let profile = try ServerProfile(name: "", address: address.baseURL.absoluteString,
                                        allowInsecurePublicHTTP: address.httpScope == .publicNetwork)
        let api = try APIClient(profile: profile, secrets: InMemorySecretStore())
        defer { api.invalidate() }
        return try await withThrowingTaskGroup(of: ServerProbe.self) { group in
            group.addTask {
                async let health = api.health()
                async let auth = try? api.authMe()
                let response = try await health
                guard response.status == "ok", !response.version.isEmpty else {
                    throw DyVaultError.decoding(redactedDescription: "Invalid health response")
                }
                return await ServerProbe(address: address, health: response, nonLoopbackWarning: auth?.nonLoopbackWarning == true)
            }
            group.addTask {
                try await Task.sleep(for: .seconds(8))
                throw DyVaultError.transport(.timedOut, redactedDescription: "检测请求超过 8 秒")
            }
            defer { group.cancelAll() }
            guard let result = try await group.next() else { throw CancellationError() }
            return result
        }
    }

    @MainActor
    static func connect(_ profile: ServerProfile, credential: String, app: VaultAppState) async throws {
        if let session = app.session, session.profile.id == profile.id, session.profile.baseURL == profile.baseURL,
           session.profile.authMethod == .sessionCookie, profile.authMethod == .sessionCookie,
           session.authState != .authenticated, !session.modeChanged, session.profile.name == profile.name {
            _ = try await session.login(password: credential)
            return
        }

        let staged = InMemorySecretStore()
        let api = try APIClient(profile: profile, secrets: staged)
        defer { api.invalidate() }
        switch profile.authMethod {
        case .local:
            let auth = try await api.authMe()
            guard auth.authenticated && auth.authMode == .local else {
                throw DyVaultError.clientValidation("服务器的登录模式已变更，请重新检测。")
            }
        case .sessionCookie:
            let auth = try await api.login(.init(password: credential))
            guard auth.authenticated else {
                throw DyVaultError.clientValidation("服务器没有完成口令登录。")
            }
        case .apiKey:
            try await api.auth.installAPIKey(credential)
            _ = try await api.stats()
            let auth = try await api.authMe()
            guard auth.authenticated && auth.authMode == .password else {
                throw DyVaultError.clientValidation("服务器的登录模式已变更，请重新检测。")
            }
        }
        try Task.checkCancellation()
        try await app.activateVerifiedProfile(profile, from: staged)
    }
}

struct ConnectionIssue {
    let title: String
    let detail: String?
    var retryAfter: TimeInterval? = nil

    init(_ error: any Error, probe: Bool, method: AuthMethod) {
        switch error {
        case DyVaultError.transport(.appTransportSecurityRequiresSecureConnection, _):
            title = "系统 ATS 阻止了明文连接。"
            detail = "请使用 HTTPS，或使用系统允许的受信任本地网络地址。"
        case DyVaultError.transport(let code, let description):
            if [.secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate,
                .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .clientCertificateRejected].contains(code) {
                title = "HTTPS 安全连接建立失败，请检查服务器证书配置。"
            } else {
                title = "无法连接到该服务器，请检查地址、端口与网络连通性。"
            }
            detail = Redactor.redact(description)
        case DyVaultError.unexpectedRedirect:
            title = "服务器返回了重定向。"
            detail = "请填写最终访问地址，并确认反向代理直接转发 /api/v1 请求。"
        case DyVaultError.api(404, _, _, _, _) where probe, DyVaultError.decoding where probe:
            title = "该地址不是有效的 dy-vault 服务。"
            detail = "请核对反向代理路径，并使用服务器地址而非 API 端点。"
        case DyVaultError.api(401, _, _, _, _) where !probe:
            title = method == .apiKey ? "API Key 无效或已被吊销，请核对后重试。" : "管理员口令错误，请重试。"
            detail = nil
        case DyVaultError.api(429, _, _, _, let retry):
            title = "登录失败次数过多，请稍后再试。"
            detail = nil
            retryAfter = retry ?? 60
        case DyVaultError.api(403, _, _, _, _):
            title = "服务器拒绝了此请求，请核对访问地址与反向代理配置。"
            detail = "使用管理员口令时，请核对同源地址、转发协议与 DY_VAULT_TRUSTED_PROXIES。"
        default:
            title = vaultErrorMessage(error)
            detail = nil
        }
    }
}

func vaultErrorMessage(_ error: any Error) -> String {
    if error is KeychainError { return "无法访问钥匙串，请解锁设备后重试。" }
    return Redactor.redact(error.localizedDescription)
}

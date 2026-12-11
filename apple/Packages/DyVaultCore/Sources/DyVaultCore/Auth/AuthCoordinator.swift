import Foundation

public struct ServerCapabilities: Equatable, Sendable {
    public let canManageStorage: Bool
    public let canManageNotificationChannels: Bool
    public let canViewApiKeys: Bool
    public let canManageApiKeys: Bool
    public let canLogoutSession: Bool
    public let isBearerReadOnlyAdmin: Bool

    public static func resolve(authMode: AuthMode, method: AuthMethod, authenticated: Bool) -> Self {
        let session = authenticated && authMode == .password && method == .sessionCookie
        let bearer = authenticated && authMode == .password && method == .apiKey
        return .init(canManageStorage: session || (authenticated && authMode == .local),
                     canManageNotificationChannels: session || (authenticated && authMode == .local),
                     canViewApiKeys: session || bearer, canManageApiKeys: session,
                     canLogoutSession: session, isBearerReadOnlyAdmin: bearer)
    }
}

public enum UnauthorizedSource: Sendable, Equatable {
    case api, sse, media
}

public enum AuthState: Sendable, Equatable {
    case unverified
    case authenticated
    case unauthenticated(Reason)

    public enum Reason: Sendable, Equatable {
        case sessionExpired, apiKeyRejected, loggedOut, modeChanged
    }
}

public struct AuthUpdate: Sendable, Equatable {
    public let epoch: UInt64
    public let state: AuthState
}

public struct AuthSnapshot: Sendable {
    public let epoch: UInt64
    public let headers: [String: String]
}

public protocol AuthCredentialProvider: Sendable {
    func credentials(for url: URL) async throws -> AuthSnapshot
}

public protocol UnauthorizedHandler: Sendable {
    func handleUnauthorized(requestEpoch: UInt64, source: UnauthorizedSource) async
}

public actor AuthCoordinator: AuthCredentialProvider, UnauthorizedHandler {
    public let origin: CanonicalOrigin
    public let method: AuthMethod
    public let serverID: UUID
    public private(set) var authEpoch: UInt64 = 0
    public private(set) var state: AuthState = .unverified
    private let jar: SessionCookieJar
    private let secrets: any SecretStore
    private var mutatingCredentials = false
    private var closed = false
    private var lastPublished = AuthUpdate(epoch: 0, state: .unverified)
    private var mutationWaiters: [CheckedContinuation<Void, Never>] = []
    private var observers: [UUID: AsyncStream<AuthUpdate>.Continuation] = [:]

    public init(serverID: UUID, origin: CanonicalOrigin, method: AuthMethod, secrets: any SecretStore) {
        self.serverID = serverID
        self.origin = origin
        self.method = method
        self.secrets = secrets
        self.jar = SessionCookieJar(serverID: serverID, origin: origin, secrets: secrets)
    }

    public func snapshot() -> AuthUpdate { AuthUpdate(epoch: authEpoch, state: state) }

    public func updates() -> AsyncStream<AuthUpdate> {
        let id = UUID()
        let pair = AsyncStream<AuthUpdate>.makeStream(bufferingPolicy: .bufferingNewest(8))
        pair.continuation.yield(snapshot())
        guard !closed else {
            pair.continuation.finish()
            return pair.stream
        }
        observers[id] = pair.continuation
        pair.continuation.onTermination = { [weak self] _ in
            Task { await self?.removeObserver(id) }
        }
        return pair.stream
    }

    public func credentials(for url: URL) async throws -> AuthSnapshot {
        guard (try? CanonicalOrigin(url: url)) == origin else { return .init(epoch: authEpoch, headers: [:]) }
        while true {
            while mutatingCredentials { await waitForMutation() }
            guard !closed, !Task.isCancelled else { throw DyVaultError.cancelled }
            let epoch = authEpoch
            if case .unauthenticated = state { return .init(epoch: epoch, headers: [:]) }
            let headers: [String: String]
            switch method {
            case .local:
                headers = [:]
            case .sessionCookie:
                headers = try await jar.cookieHeader(for: url).map { ["Cookie": $0] } ?? [:]
            case .apiKey:
                if let data = try await secrets.read(.apiKey, serverID: serverID),
                   let key = String(data: data, encoding: .utf8), Self.isValidAPIKey(key) {
                    headers = ["Authorization": "Bearer \(key)"]
                } else {
                    headers = [:]
                }
            }
            if mutatingCredentials { continue }
            guard !closed, !Task.isCancelled else { throw DyVaultError.cancelled }
            if authEpoch == epoch { return .init(epoch: epoch, headers: headers) }
        }
    }

    public static func isValidAPIKey(_ key: String) -> Bool {
        key.range(of: #"\Adyv_[A-Za-z0-9_-]+\z"#, options: .regularExpression) != nil
    }

    public func installAPIKey(_ key: String) async throws {
        guard method == .apiKey, Self.isValidAPIKey(key) else { throw DyVaultError.invalidAPIKeyFormat }
        try beginMutation()
        defer { finishMutation() }
        try await secrets.write(Data(key.utf8), kind: .apiKey, serverID: serverID)
        authEpoch &+= 1
        publish(.unverified)
    }

    func observe(_ view: AuthView, requestEpoch: UInt64) {
        guard !closed, requestEpoch == authEpoch, view.authenticated, !mutatingCredentials,
              (view.authMode == .local) == (method == .local) else { return }
        if case .unauthenticated = state { return }
        publish(.authenticated)
    }

    func acceptCookie(_ header: String?, from url: URL, requestEpoch: UInt64, login: Bool) async throws {
        guard !closed, method == .sessionCookie, requestEpoch == authEpoch else {
            if login && method == .sessionCookie { throw DyVaultError.cancelled }
            return
        }
        guard let header else {
            if login { throw DyVaultError.missingSessionCookie }
            return
        }
        if mutatingCredentials && !login { return }
        try beginMutation()
        defer { finishMutation() }
        let changed = try await jar.capture(header, from: url, required: login)
        if changed || login {
            authEpoch &+= 1
            if try await jar.cookieHeader(for: url) != nil || login {
                publish(.authenticated)
            } else {
                publish(.unauthenticated(.loggedOut))
            }
        }
    }

    public func handleUnauthorized(requestEpoch: UInt64, source: UnauthorizedSource) async {
        guard method != .local else { return }
        if case .unauthenticated = state { return }
        await markUnauthenticated(method == .sessionCookie ? .sessionExpired : .apiKeyRejected,
                                  clearSession: method == .sessionCookie, requestEpoch: requestEpoch)
    }

    public func markUnauthenticated(_ reason: AuthState.Reason, clearSession: Bool, requestEpoch: UInt64) async {
        while mutatingCredentials { await waitForMutation() }
        guard !closed, requestEpoch == authEpoch else { return }
        mutatingCredentials = true
        defer { finishMutation() }
        authEpoch &+= 1
        publish(.unauthenticated(reason))
        if clearSession { try? await jar.clear() }
    }

    public func clearSession(requestEpoch: UInt64? = nil) async throws {
        while mutatingCredentials { await waitForMutation() }
        if let requestEpoch, requestEpoch != authEpoch { return }
        try beginMutation()
        defer { finishMutation() }
        authEpoch &+= 1
        publish(.unauthenticated(.loggedOut))
        try await jar.clear()
    }

    func close() async {
        closed = true
        for observer in observers.values { observer.finish() }
        observers.removeAll()
        if mutatingCredentials { await waitForMutation() }
        await jar.discardMemory()
        authEpoch &+= 1
    }

    private func waitForMutation() async {
        await withCheckedContinuation { mutationWaiters.append($0) }
    }

    private func finishMutation() {
        mutatingCredentials = false
        let waiters = mutationWaiters
        mutationWaiters.removeAll()
        for waiter in waiters { waiter.resume() }
    }

    private func beginMutation() throws {
        guard !closed, !mutatingCredentials else { throw DyVaultError.cancelled }
        mutatingCredentials = true
    }

    private func publish(_ next: AuthState) {
        state = next
        let update = snapshot()
        guard !closed, update != lastPublished else { return }
        lastPublished = update
        for observer in observers.values { observer.yield(update) }
    }

    private func removeObserver(_ id: UUID) {
        observers.removeValue(forKey: id)
    }
}

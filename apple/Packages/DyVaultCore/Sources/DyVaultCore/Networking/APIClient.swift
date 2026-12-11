import Foundation

public final class RedirectGuardDelegate: NSObject, URLSessionTaskDelegate, Sendable {
    public func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

struct URLSessionBundle: Sendable {
    let api: URLSession
    let sse: URLSession
    let media: URLSession

    init(protocolClasses: [AnyClass]?) {
        let guardDelegate = RedirectGuardDelegate()
        func session(requestTimeout: TimeInterval, resourceTimeout: TimeInterval) -> URLSession {
            let config = URLSessionConfiguration.ephemeral
            config.httpShouldSetCookies = false
            config.httpCookieAcceptPolicy = .never
            config.httpCookieStorage = nil
            config.urlCredentialStorage = nil
            config.urlCache = nil
            config.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
            config.timeoutIntervalForRequest = requestTimeout
            config.timeoutIntervalForResource = resourceTimeout
            if let protocolClasses { config.protocolClasses = protocolClasses }
            return URLSession(configuration: config, delegate: guardDelegate, delegateQueue: nil)
        }
        api = session(requestTimeout: 30, resourceTimeout: 120)
        sse = session(requestTimeout: 75, resourceTimeout: .greatestFiniteMagnitude)
        media = session(requestTimeout: 75, resourceTimeout: .greatestFiniteMagnitude)
    }

    func invalidate() {
        for session in [api, sse, media] { session.invalidateAndCancel() }
    }
}

enum HTTPMethod: String, Sendable {
    case get = "GET", head = "HEAD", post = "POST", patch = "PATCH", put = "PUT", delete = "DELETE"

    var isUnsafe: Bool { self != .get && self != .head }
}

struct PreparedRequest {
    let request: URLRequest
    let epoch: UInt64
    let path: String
}

public final class APIClient: Sendable {
    public let profile: ServerProfile
    public let origin: CanonicalOrigin
    public let auth: AuthCoordinator
    let sessions: URLSessionBundle

    public init(profile: ServerProfile, secrets: any SecretStore, protocolClasses: [AnyClass]? = nil) throws {
        self.profile = profile
        let validation = try ServerURLValidator.normalize(profile.baseURL.absoluteString,
            allowInsecurePublicHTTP: profile.allowInsecurePublicHTTP)
        origin = validation.origin
        try validate(validation.baseURL == profile.baseURL, "Server URL must be normalized")
        auth = AuthCoordinator(serverID: profile.id, origin: validation.origin, method: profile.authMethod, secrets: secrets)
        sessions = URLSessionBundle(protocolClasses: protocolClasses)
    }

    deinit { sessions.invalidate() }

    public func invalidate() { sessions.invalidate() }

    func prepare(
        _ method: HTTPMethod, _ path: String, query: [URLQueryItem] = [],
        body: Data? = nil, publicRequest: Bool = false, headers: [String: String] = [:],
        includeCapabilities: Bool = true
    ) async throws -> PreparedRequest {
        guard var components = URLComponents(string: profile.baseURL.absoluteString + "/api/v1" + path) else {
            throw DyVaultError.invalidServerURL(.invalidPath)
        }
        if !query.isEmpty {
            components.queryItems = query
            // Starlette decodes query strings as form data, where a bare plus means space.
            components.percentEncodedQuery = components.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let url = components.url, try CanonicalOrigin(url: url) == origin else {
            throw DyVaultError.invalidServerURL(.invalidPath)
        }
        for item in query where ["account_id", "job_id", "collection_id", "creator_id"].contains(item.name) {
            try validate(item.value.flatMap(Int64.init).map { $0 > 0 } == true, "Invalid record ID")
        }
        let snapshot: AuthSnapshot
        if publicRequest {
            snapshot = .init(epoch: await auth.authEpoch, headers: [:])
        } else {
            snapshot = try await auth.credentials(for: url)
        }
        var request = URLRequest(url: url)
        request.httpMethod = method.rawValue
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        for (key, value) in headers { request.setValue(value, forHTTPHeaderField: key) }
        request.setValue(includeCapabilities ? "creators" : nil, forHTTPHeaderField: "X-DyVault-Capabilities")
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        request.setValue(snapshot.headers["Cookie"], forHTTPHeaderField: "Cookie")
        request.setValue(snapshot.headers["Authorization"], forHTTPHeaderField: "Authorization")
        let csrf = path == "/auth/login" || path == "/auth/logout" || (method.isUnsafe && profile.authMethod != .apiKey)
        request.setValue(csrf ? origin.headerValue : nil, forHTTPHeaderField: "Origin")
        return .init(request: request, epoch: snapshot.epoch, path: path)
    }

    func response(
        _ response: URLResponse, data: Data = Data(), prepared: PreparedRequest,
        accepting: Set<Int>, source: UnauthorizedSource = .api, unauthorizedEpoch: UInt64? = nil
    ) async throws -> HTTPURLResponse {
        guard let http = response as? HTTPURLResponse else { throw DyVaultError.decoding(redactedDescription: "Expected HTTP response") }
        if (300...399).contains(http.statusCode), !accepting.contains(http.statusCode) {
            let host = http.value(forHTTPHeaderField: "Location")
                .flatMap { URL(string: $0, relativeTo: http.url)?.absoluteURL.host() }.map(Redactor.redact)
            throw DyVaultError.unexpectedRedirect(status: http.statusCode, targetHost: host)
        }
        if http.statusCode == 401 && prepared.path != "/auth/login" && prepared.path != "/auth/me" {
            await auth.handleUnauthorized(requestEpoch: unauthorizedEpoch ?? prepared.epoch, source: source)
        }
        guard accepting.contains(http.statusCode) else {
            let detail = (try? APICoding.decoder().decode(APIErrorEnvelope.self, from: data))?.error
            let retry = http.value(forHTTPHeaderField: "Retry-After").flatMap { TimeInterval($0) }
            let fallback = HTTPURLResponse.localizedString(forStatusCode: http.statusCode)
            let code = switch http.statusCode {
            case 401: "UNAUTHORIZED"
            case 404: "NOT_FOUND"
            case 409: source == .media ? "ASSET_NOT_READY" : "HTTP_409"
            case 416: "RANGE_NOT_SATISFIABLE"
            case 503 where data.isEmpty && source == .sse: "SSE_UNAVAILABLE"
            case 503 where data.isEmpty && source == .media && prepared.request.httpMethod == "HEAD"
                && http.isJSONContentType: "STORAGE_OFFLINE"
            default: "HTTP_\(http.statusCode)"
            }
            throw DyVaultError.api(status: http.statusCode, code: detail.map { Redactor.redact($0.code) } ?? code,
                                   message: Redactor.redact(detail?.message ?? fallback),
                                   details: Redactor.redact(detail?.details ?? [:]), retryAfter: retry)
        }
        if prepared.path != "/auth/logout", let url = http.url,
           prepared.path == "/auth/login" || http.value(forHTTPHeaderField: "Set-Cookie") != nil {
            try await auth.acceptCookie(http.value(forHTTPHeaderField: "Set-Cookie"), from: url,
                                         requestEpoch: prepared.epoch, login: prepared.path == "/auth/login")
        }
        return http
    }

    func perform(
        _ method: HTTPMethod, _ path: String, query: [URLQueryItem] = [],
        input: (any Encodable & Sendable)? = nil, bodyLimit: Int? = nil, accepting: Set<Int> = [200],
        publicRequest: Bool = false
    ) async throws -> (Data, UInt64) {
        let body = try input.map { try APICoding.encoder().encode($0) }
        if let bodyLimit, let body { try validate(body.count <= bodyLimit, "JSON request exceeds byte limit") }
        let prepared = try await prepare(method, path, query: query, body: body, publicRequest: publicRequest)
        let (data, urlResponse) = try await network { try await sessions.api.data(for: prepared.request) }
        _ = try await response(urlResponse, data: data, prepared: prepared, accepting: accepting)
        return (data, prepared.epoch)
    }

    func json<T: Decodable & Sendable>(
        _ method: HTTPMethod, _ path: String, query: [URLQueryItem] = [],
        input: (any Encodable & Sendable)? = nil, bodyLimit: Int? = nil, accepting: Set<Int> = [200],
        publicRequest: Bool = false
    ) async throws -> T {
        let (data, _) = try await perform(method, path, query: query, input: input, bodyLimit: bodyLimit,
                                         accepting: accepting, publicRequest: publicRequest)
        return try decode(T.self, data)
    }

    func decode<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        do { return try APICoding.decoder().decode(type, from: data) }
        catch { throw DyVaultError.decoding(redactedDescription: Redactor.redact(String(describing: error))) }
    }

    func network<T>(_ action: () async throws -> T) async throws -> T {
        do { return try await action() }
        catch is CancellationError { throw DyVaultError.cancelled }
        catch let error as URLError {
            if error.code == .cancelled { throw DyVaultError.cancelled }
            throw DyVaultError.transport(error.code, redactedDescription: Redactor.redact(error.localizedDescription))
        }
    }
}

func recordPath(_ path: String, _ id: RecordID, _ suffix: String = "") throws -> String {
    try validate(id > 0, "Invalid record ID")
    return "\(path)/\(id)\(suffix)"
}

func pageQuery(_ page: Int32, _ pageSize: Int) throws -> [URLQueryItem] {
    try validate(page > 0 && (1...100).contains(pageSize), "Invalid pagination")
    return query([("page", page), ("page_size", pageSize)])
}

extension HTTPURLResponse {
    var isJSONContentType: Bool {
        guard let value = value(forHTTPHeaderField: "Content-Type")?
            .split(separator: ";", maxSplits: 1).first?
            .trimmingCharacters(in: .whitespacesAndNewlines).lowercased() else { return false }
        return value == "application/json" || value.hasSuffix("+json")
    }
}

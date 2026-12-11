import Foundation
import os

public struct ExternalAvatarURLValidator: Sendable {
    public let serverOrigin: CanonicalOrigin

    private static let domains = ["douyinpic.com", "bytedance.com", "byteimg.com", "pstatp.com", "snssdk.com"]

    public init(serverOrigin: CanonicalOrigin) {
        self.serverOrigin = serverOrigin
    }

    public func validate(_ value: String) throws -> URL {
        guard value.unicodeScalars.count <= 2048,
              !value.unicodeScalars.contains(where: {
                  $0.properties.isWhitespace || $0.properties.generalCategory == .control || $0 == "\\"
              }),
              let schemeEnd = value.range(of: "://"), value[..<schemeEnd.lowerBound].lowercased() == "https",
              let components = URLComponents(string: value),
              components.port == nil, components.user == nil, components.password == nil else {
            throw DyVaultError.invalidMediaPath
        }
        // Check the authority in the original spelling before Foundation applies URL normalization.
        let authority = value[schemeEnd.upperBound...].prefix { !"/?#".contains($0) }.lowercased()
        guard !authority.contains(where: { ":@%".contains($0) }), !authority.hasSuffix("."),
              let url = components.url, let origin = try? CanonicalOrigin(url: url), origin != serverOrigin,
              Self.domains.contains(where: { origin.host == $0 || origin.host.hasSuffix("." + $0) }) else {
            throw DyVaultError.invalidMediaPath
        }
        return url
    }

    func request(for value: String) throws -> URLRequest {
        var request = URLRequest(url: try validate(value))
        request.httpShouldHandleCookies = false
        request.setValue("image/*", forHTTPHeaderField: "Accept")
        return request
    }
}

final class ExternalAvatarRedirectDelegate: NSObject, URLSessionTaskDelegate, Sendable {
    private let validator: ExternalAvatarURLValidator
    private let redirectCounts = OSAllocatedUnfairLock(initialState: [Int: Int]())

    init(validator: ExternalAvatarURLValidator) {
        self.validator = validator
    }

    func redirectRequest(taskID: Int, url: URL?) -> URLRequest? {
        guard let url, let request = try? validator.request(for: url.absoluteString) else { return nil }
        return redirectCounts.withLock { counts in
            let count = counts[taskID, default: 0]
            guard count < 2 else { return nil }
            counts[taskID] = count + 1
            return request
        }
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(redirectRequest(taskID: task.taskIdentifier, url: request.url))
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        redirectCounts.withLock { _ = $0.removeValue(forKey: task.taskIdentifier) }
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        let method = challenge.protectionSpace.authenticationMethod
        completionHandler(method == NSURLAuthenticationMethodServerTrust ? .performDefaultHandling : .cancelAuthenticationChallenge, nil)
    }
}

public actor ExternalPreviewImageCache {
    private struct Key: Hashable {
        let url: URL
        let bucket: ImageSizeBucket

        var cacheKey: NSString { (bucket.rawValue + "|" + url.absoluteString) as NSString }
    }

    private struct Flight {
        let id: UUID
        let task: Task<Void, Never>
        var waiters: [UUID: CheckedContinuation<DecodedImage, any Error>]
    }

    private let validator: ExternalAvatarURLValidator
    private let session: URLSession
    private let memory = NSCache<NSString, DecodedImage>()
    private var flights: [Key: Flight] = [:]
    private var invalidated = false
    private var revision: UInt64 = 0
    private static let byteLimit = 8 * 1024 * 1024

    public init(serverOrigin: CanonicalOrigin) {
        self.init(serverOrigin: serverOrigin, protocolClasses: nil)
    }

    init(serverOrigin: CanonicalOrigin, protocolClasses: [AnyClass]?) {
        let validator = ExternalAvatarURLValidator(serverOrigin: serverOrigin)
        self.validator = validator
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpShouldSetCookies = false
        configuration.httpCookieAcceptPolicy = .never
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        configuration.timeoutIntervalForRequest = 20
        configuration.timeoutIntervalForResource = 45
        if let protocolClasses { configuration.protocolClasses = protocolClasses }
        session = URLSession(configuration: configuration, delegate: ExternalAvatarRedirectDelegate(validator: validator),
                             delegateQueue: nil)
        memory.totalCostLimit = 20 * 1024 * 1024
        memory.countLimit = 128
    }

    deinit { session.invalidateAndCancel() }

    public func image(_ value: String, bucket: ImageSizeBucket = .thumb) async throws -> DecodedImage {
        try Task.checkCancellation()
        guard !invalidated else { throw DyVaultError.cancelled }
        let request = try validator.request(for: value)
        guard let url = request.url else { throw DyVaultError.invalidMediaPath }
        let key = Key(url: url, bucket: bucket)
        if let cached = memory.object(forKey: key.cacheKey) { return cached }
        let current = revision
        let result: Result<DecodedImage, any Error>
        do { result = .success(try await waitForImage(key: key, request: request)) }
        catch { result = .failure(error) }
        guard revision == current else { throw DyVaultError.cancelled }
        try Task.checkCancellation()
        return try result.get()
    }

    private func waitForImage(key: Key, request: URLRequest) async throws -> DecodedImage {
        let waiterID = UUID()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { waiter in
                guard !Task.isCancelled else {
                    waiter.resume(throwing: CancellationError())
                    return
                }
                if flights[key] != nil {
                    flights[key]?.waiters[waiterID] = waiter
                    return
                }
                let flightID = UUID()
                let task = Task.detached(priority: .utility) { [weak self, session, validator] in
                    let result: Result<DecodedImage, any Error>
                    do {
                        result = .success(try await Self.download(request, session: session, validator: validator, bucket: key.bucket))
                    } catch {
                        result = .failure(error)
                    }
                    await self?.finish(key: key, flightID: flightID, result: result)
                }
                flights[key] = .init(id: flightID, task: task, waiters: [waiterID: waiter])
            }
        } onCancel: {
            Task { await self.cancel(key: key, waiterID: waiterID) }
        }
    }

    private static func download(_ request: URLRequest, session: URLSession, validator: ExternalAvatarURLValidator,
                                 bucket: ImageSizeBucket) async throws -> DecodedImage {
        let (bytes, response) = try await session.bytes(for: request)
        defer { bytes.task.cancel() }
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              http.mimeType?.lowercased().hasPrefix("image/") == true,
              let finalURL = http.url else { throw ImageCacheError.unexpectedResponse }
        _ = try validator.validate(finalURL.absoluteString)
        guard http.expectedContentLength <= Self.byteLimit else { throw ImageCacheError.tooLarge }
        let data = try await ImagePayloadDecoder.readImageBytes(bytes, limit: Self.byteLimit)
        return try ImagePayloadDecoder.decode(data, bucket: bucket, stale: false)
    }

    private func finish(key: Key, flightID: UUID, result: Result<DecodedImage, any Error>) {
        guard let flight = flights[key], flight.id == flightID else { return }
        flights.removeValue(forKey: key)
        if case .success(let image) = result {
            memory.setObject(image, forKey: key.cacheKey, cost: image.cgImage.bytesPerRow * image.pixelHeight)
        }
        for waiter in flight.waiters.values { waiter.resume(with: result) }
    }

    private func cancel(key: Key, waiterID: UUID) {
        guard var flight = flights[key], let waiter = flight.waiters.removeValue(forKey: waiterID) else { return }
        if flight.waiters.isEmpty {
            flights.removeValue(forKey: key)
            flight.task.cancel()
        } else {
            flights[key] = flight
        }
        waiter.resume(throwing: CancellationError())
    }

    public func clearMemory() {
        revision &+= 1
        let pending = flights.values
        flights.removeAll()
        for flight in pending {
            flight.task.cancel()
            for waiter in flight.waiters.values { waiter.resume(throwing: DyVaultError.cancelled) }
        }
        memory.removeAllObjects()
    }

    public func invalidate() {
        invalidated = true
        clearMemory()
        session.invalidateAndCancel()
    }
}

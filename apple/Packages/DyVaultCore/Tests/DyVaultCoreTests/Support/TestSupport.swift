import Foundation
import Testing
@testable import DyVaultCore

struct MockResponse: Sendable {
    var status = 200
    var headers: [String: String] = ["Content-Type": "application/json"]
    var body = Data()
    var delay: Duration?

    static func json(_ json: String, status: Int = 200, headers: [String: String] = [:]) -> Self {
        .init(status: status, headers: ["Content-Type": "application/json"].merging(headers) { _, new in new },
              body: Data(json.utf8))
    }
}

final class MockHTTP: @unchecked Sendable {
    typealias Handler = @Sendable (URLRequest) -> MockResponse
    private let lock = NSLock()
    private let handler: @Sendable (URLRequest, Int) -> MockResponse
    private var recorded: [URLRequest] = []
    private var stopped: [URLRequest] = []

    init(_ handler: @escaping Handler) { self.handler = { request, _ in handler(request) } }
    init(indexed handler: @escaping @Sendable (URLRequest, Int) -> MockResponse) { self.handler = handler }
    var requests: [URLRequest] { lock.withLock { recorded } }
    var stoppedRequests: [URLRequest] { lock.withLock { stopped } }

    func recordStop(_ request: URLRequest) { lock.withLock { stopped.append(request) } }

    func fetch(_ request: URLRequest) -> MockResponse {
        let index = lock.withLock {
            recorded.append(request)
            return recorded.count
        }
        return handler(request, index)
    }
}

final class MockURLProtocol: URLProtocol, @unchecked Sendable {
    private static let endpoints = Routes()
    private let lock = NSLock()
    private var work: Task<Void, Never>?

    private final class Routes: @unchecked Sendable {
        let lock = NSLock()
        var values: [String: MockHTTP] = [:]
        func set(_ handler: MockHTTP?, for host: String) { lock.withLock { values[host] = handler } }
        func get(_ host: String) -> MockHTTP? { lock.withLock { values[host] } }
    }

    static func register(_ mock: MockHTTP, for url: URL) {
        endpoints.set(mock, for: url.host()!)
    }

    static func unregister(_ url: URL) { endpoints.set(nil, for: url.host()!) }
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url, let host = url.host(), let mock = Self.endpoints.get(host) else {
            client?.urlProtocol(self, didFailWithError: URLError(.unsupportedURL))
            return
        }
        let result = mock.fetch(request)
        struct WeakBox: @unchecked Sendable { weak var value: MockURLProtocol? }
        let box = WeakBox(value: self)
        let task = Task {
            if let delay = result.delay {
                do { try await Task.sleep(for: delay) } catch { return }
            }
            guard let proto = box.value, !Task.isCancelled,
                  let response = HTTPURLResponse(url: url, statusCode: result.status,
                                                 httpVersion: "HTTP/1.1", headerFields: result.headers) else { return }
            proto.client?.urlProtocol(proto, didReceive: response, cacheStoragePolicy: .notAllowed)
            if !result.body.isEmpty { proto.client?.urlProtocol(proto, didLoad: result.body) }
            proto.client?.urlProtocolDidFinishLoading(proto)
        }
        lock.withLock { work = task }
    }

    override func stopLoading() {
        lock.withLock {
            work?.cancel()
            work = nil
        }
        if let host = request.url?.host() { Self.endpoints.get(host)?.recordStop(request) }
    }
}

func testProfile(_ method: AuthMethod = .local, scheme: String = "https", port: Int? = nil) throws -> ServerProfile {
    let hostname = UUID().uuidString.lowercased() + ".local"
    return try .init(name: "Fixture", address: "\(scheme)://\(hostname)\(port.map { ":\($0)" } ?? "")/vault", authMethod: method)
}

func testPaths() throws -> AppPaths {
    let home = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString, directoryHint: .isDirectory)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
    return AppPaths(applicationSupport: home.appending(path: "support"), caches: home.appending(path: "caches"),
                    temporary: home)
}

func fixture<T: Decodable>(_ json: String, as type: T.Type = T.self) throws -> T {
    try APICoding.decoder().decode(type, from: Data(json.utf8))
}

func eventual(_ condition: @escaping @MainActor () async -> Bool) async -> Bool {
    for _ in 0..<500 {
        if await condition() { return true }
        try? await Task.sleep(for: .milliseconds(4))
    }
    return false
}

final class TestClock: @unchecked Sendable {
    private struct Sleeper {
        let deadline: Date
        let continuation: CheckedContinuation<Void, any Error>
    }

    private let lock = NSLock()
    private var date = Date(timeIntervalSince1970: 1000)
    private var sleepers: [UUID: Sleeper] = [:]

    var provider: ClockProvider {
        .init(now: { self.lock.withLock { self.date } }, sleep: { try await self.sleep($0) },
              monotonic: { self.lock.withLock { .seconds(self.date.timeIntervalSince1970 - 1000) } })
    }

    var pendingCount: Int { lock.withLock { sleepers.count } }

    func advance(_ seconds: Double) {
        let ready = lock.withLock {
            date = date.addingTimeInterval(seconds)
            let ready = sleepers.filter { $0.value.deadline <= date }
            for id in ready.keys { sleepers.removeValue(forKey: id) }
            return ready
        }
        for entry in ready.values { entry.continuation.resume() }
    }

    private func sleep(_ duration: Duration) async throws {
        let id = UUID()
        let delta = Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
                lock.withLock {
                    if Task.isCancelled {
                        continuation.resume(throwing: CancellationError())
                    } else {
                        sleepers[id] = .init(deadline: date.addingTimeInterval(delta), continuation: continuation)
                    }
                }
            }
        } onCancel: {
            let sleeper = self.lock.withLock { self.sleepers.removeValue(forKey: id) }
            sleeper?.continuation.resume(throwing: CancellationError())
        }
    }
}

let testTime = "2026-12-10T14:00:00.123456Z"

func summaryFixture(_ id: RecordID, type: WorkType = .video, status: ArchiveStatus = .archived) -> String {
    """
    {"id":\(id),"platform":"douyin","aweme_id":"\(id)","work_type":"\(type.rawValue)",
     "availability":"active","archive_status":"\(status.rawValue)","is_stub":false,"desc_text":"Fixture",
     "accounts":[],"hashtags":[],"author_nickname":"Sample","first_seen_at":"\(testTime)","last_seen_at":"\(testTime)",
     "is_local_id":false,"has_import_source":false,"has_raw_initial":true,"has_raw_latest":true,
     "has_raw_tombstone":false,"image_count":0,"live_photo_count":0,"total_size_bytes":4096,"is_h265":false}
    """
}

func assetFixture(_ id: RecordID, role: AssetRole = .videoPrimary, order: Int = 0,
                  codec: String = "h264", valid: Bool = true) -> String {
    """
    {"id":\(id),"role":"\(role.rawValue)","sort_order":\(order),"status":"ready","is_h265":false,
     "video_codec":"\(codec)","retry_scheduled":false,"retry_state":"none",
     "stream_url":"\(valid ? "/api/v1/media/\(id)" : "https://outside.example/asset")"}
    """
}

func detailFixture(_ id: RecordID, type: WorkType = .video, status: ArchiveStatus = .archived,
                   assets: [String]? = nil) throws -> WorkDetail {
    try fixture("""
    \(summaryFixture(id, type: type, status: status).dropLast()),
    "storage_rel_dir":"works/\(id)","author":{"nickname":"Sample"},"music":{},"statistics":{},
    "relations":[],"collections":[],"media_assets":[\((assets ?? [assetFixture(id)]).joined(separator: ","))],
    "snapshots":[]}
    """)
}

let progressJSON = """
{"id":1,"task_id":1,"work_id":2,"asset_id":3,"job_id":4,"status":"running","bytes_downloaded":25,"bytes_total":50}
"""

let terminalDownloadJSON = """
{"id":1,"task_id":1,"work_id":2,"asset_id":3,"status":"succeeded","bytes_downloaded":50,"bytes_total":50,
 "attempt_count":1,"max_attempts":3,"retry_state":"none","retry_scheduled":false}
"""

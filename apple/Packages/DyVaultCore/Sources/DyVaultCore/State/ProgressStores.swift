import Observation

@MainActor @Observable
public final class DownloadProgressStore {
    public private(set) var isOffline = true
    private var values: [RecordID: DownloadProgressEvent] = [:]

    public init() {}
    public func progress(for id: RecordID) -> DownloadProgressEvent? { values[id] }
    public var runningDownloads: [DownloadProgressEvent] { values.values.filter { $0.status == .running } }
    func setOffline(_ offline: Bool) { isOffline = offline }
    func merge(_ progress: [RecordID: DownloadProgressEvent]) { values.merge(progress) { _, new in new } }
    func remove(_ id: RecordID) { values.removeValue(forKey: id) }
    func clear() { values.removeAll() }
}

@MainActor @Observable
public final class ImportProgressStore {
    public private(set) var isOffline = true
    private var values: [RecordID: ImportProgressEvent] = [:]

    public init() {}
    public func progress(for id: RecordID) -> ImportProgressEvent? { values[id] }
    func setOffline(_ offline: Bool) { isOffline = offline }
    func merge(_ progress: [RecordID: ImportProgressEvent]) { values.merge(progress) { _, new in new } }
    func remove(_ id: RecordID) { values.removeValue(forKey: id) }
    func clear() { values.removeAll() }
}

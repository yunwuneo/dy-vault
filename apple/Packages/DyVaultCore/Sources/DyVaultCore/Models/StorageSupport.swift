import Foundation

public enum StoragePathIssue: String, Error, Equatable, Sendable {
    case empty, notAbsolute, invalidCharacters, pathTooLong, componentTooLong
    case windowsDrive, systemPath, sameAsCurrent, insideData, overlapsProtectedPath, outsideAllowedRoots
}

public enum StoragePathValidator {
    private static let systemPrefixes: Set<Substring> = [
        "proc", "sys", "dev", "etc", "root", "boot", "bin", "sbin", "usr", "lib", "lib64",
    ]

    public static func issue(for path: String, currentPath: String, dataPath: String = "/data",
                             importPath: String? = nil, frontendPath: String? = nil,
                             allowedRoots: [String] = []) -> StoragePathIssue? {
        if path.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return .empty }
        if !path.hasPrefix("/") { return .notAbsolute }
        if path.unicodeScalars.count > 1024 { return .pathTooLong }

        let parts = path.split(separator: "/")
        if path.unicodeScalars.contains(where: { $0.properties.generalCategory == .control || $0 == "\\" })
            || parts.contains(where: { $0 == "." || $0 == ".." }) { return .invalidCharacters }
        if parts.contains(where: { $0.utf8.count > 255 }) { return .componentTooLong }
        if path.hasPrefix("//") || path.range(of: #"^/+[A-Za-z]:"#, options: .regularExpression) != nil {
            return .windowsDrive
        }
        guard let first = parts.first, !systemPrefixes.contains(first) else { return .systemPath }
        // The server also checks the filesystem type and mount point for removable media.
        if first == "run" && (parts.count < 4 || parts[1] != "media") { return .systemPath }

        let target = normalized(path)
        let current = normalized(currentPath)
        let data = normalized(dataPath)
        if !allowedRoots.isEmpty && !allowedRoots.contains(where: { within(target, normalized($0)) }) {
            return .outsideAllowedRoots
        }
        if target == current { return .sameAsCurrent }
        if within(target, data) { return .insideData }
        let protected = [currentPath, dataPath, importPath, frontendPath].compactMap { $0 }.map(normalized)
        if protected.contains(where: { within(target, $0) || within($0, target) }) {
            return .overlapsProtectedPath
        }
        return nil
    }

    public static func normalized(_ path: String) -> String {
        "/" + path.split(separator: "/").joined(separator: "/")
    }

    private static func within(_ path: String, _ parent: String) -> Bool {
        parent == "/" || path == parent || path.hasPrefix(parent + "/")
    }
}

public enum StoragePathFormatter {
    public static func shortPath(_ path: String, maxLength: Int = 48) -> String {
        let limit = max(0, maxLength)
        let characters = path.unicodeScalars
        if characters.count <= limit { return path }
        if limit <= 1 { return limit == 1 ? "…" : "" }
        let segments = path.split(separator: "/")
        let root = path.hasPrefix("/") ? "/" : ""
        let first = root + (segments.first ?? "")
        if segments.count > 3 {
            let compact = first + "/…/" + segments.suffix(2).joined(separator: "/")
            if compact.unicodeScalars.count <= limit { return compact }
        }
        let prefix = min(first.unicodeScalars.count, limit / 2)
        return String(characters.prefix(prefix)) + "…" + String(characters.suffix(limit - prefix - 1))
    }
}

public enum WritePausedReason: Equatable, Sendable {
    case storageUnavailable(readOnly: Bool)
    case migration

    public static func resolve(storage: StorageStatusView?, stats: Stats?) -> Self? {
        switch storage?.health ?? stats?.storageStatus {
        case .offline: return .storageUnavailable(readOnly: false)
        case .readOnly: return .storageUnavailable(readOnly: true)
        default: break
        }
        let active = storage?.activeMigration?.summary
        if active?.isMigrating == true || (active?.cleanupStatus != .running && stats?.storageMigrationActive == true) {
            return .migration
        }
        return nil
    }
}

public enum StorageProgressMath {
    public static func etaSeconds(bytesRemaining: Int64, bytesPerSec: Double?) -> Int64? {
        if bytesRemaining <= 0 { return 0 }
        guard let bytesPerSec, bytesPerSec.isFinite, bytesPerSec > 0 else { return nil }
        return Int64(exactly: ceil(Double(bytesRemaining) / bytesPerSec))
    }

    public static func migrationPercent(_ migration: StorageMigrationView, live: StorageProgressEvent? = nil) -> Int? {
        if migration.status == .succeeded { return 100 }
        let snapshot = migration.status == .running && live?.id == migration.id ? live : nil
        let stage = snapshot?.currentStage ?? migration.currentStage
        if stage == .preparing || stage == .scanning || migration.status == .switching { return nil }
        let bytes = max(Double(migration.bytesCopied) + Double(migration.bytesSkipped),
                        Double(snapshot?.bytesCopied ?? 0) + Double(snapshot?.bytesSkipped ?? 0))
        let total = max(migration.bytesTotal, snapshot?.bytesTotal ?? 0)
        let files = max(Double(migration.filesCopied) + Double(migration.filesSkipped),
                        Double(snapshot?.filesCopied ?? 0) + Double(snapshot?.filesSkipped ?? 0))
        let totalFiles = max(migration.filesTotal, snapshot?.filesTotal ?? 0)
        if total > 0 { return percent(bytes, total: total) }
        if totalFiles > 0 { return percent(files, total: totalFiles) }
        return nil
    }

    private static func percent(_ value: Double, total: Int64) -> Int {
        Int(floor(max(0, min(1, value / Double(total))) * 100))
    }
}

public struct StorageConfirmationRequirement: Codable, Equatable, Sendable {
    public let requiresNonEmptyConfirmation: Bool
    public let requiresMismatchConfirmation: Bool

    private enum CodingKeys: String, CodingKey {
        case requiresNonEmptyConfirmation = "requires_non_empty_confirmation"
        case requiresMismatchConfirmation = "requires_mismatch_confirmation"
    }
}

public struct StorageBusyDetails: Codable, Equatable, Sendable {
    public let activeSyncJobs: Int64
    public let activeDownloadTasks: Int64
    public let activeImportBatches: Int64
    public let stagedBatchIDs: [RecordID]

    private enum CodingKeys: String, CodingKey {
        case activeSyncJobs = "active_sync_jobs"
        case activeDownloadTasks = "active_download_tasks"
        case activeImportBatches = "active_import_batches"
        case stagedBatchIDs = "staged_batch_ids"
    }
}

public extension DyVaultError {
    var isStorageForbidden: Bool {
        guard case .api(403, "FORBIDDEN", let message, _, _) = self else { return false }
        return message != "Request must come from the same origin"
    }

    var isStorageOffline: Bool {
        if case .api(_, "STORAGE_OFFLINE", _, _, _) = self { return true }
        return false
    }

    var isStorageReadOnly: Bool {
        if case .api(_, "STORAGE_READ_ONLY", _, _, _) = self { return true }
        return false
    }

    var storageConfirmationRequirement: StorageConfirmationRequirement? {
        decodeDetails(StorageConfirmationRequirement.self, code: "STORAGE_CONFIRMATION_REQUIRED", status: 409)
    }

    var storageBusyDetails: StorageBusyDetails? {
        decodeDetails(StorageBusyDetails.self, code: "STORAGE_BUSY", status: 409)
    }

    var storageStagedBatchIDs: [RecordID] {
        guard case .api(409, let code, _, let details, _) = self,
              code == "STORAGE_BUSY" || code == "STORAGE_IMPORT_STAGING_ACTIVE",
              case .array(let values) = details["staged_batch_ids"] else { return [] }
        return values.compactMap {
            guard case .integer(let id) = $0, id > 0 else { return nil }
            return id
        }
    }
}

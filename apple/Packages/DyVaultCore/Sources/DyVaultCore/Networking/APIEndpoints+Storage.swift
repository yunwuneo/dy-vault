import Foundation

public extension APIClient {
    func storageStatus() async throws -> StorageStatusView {
        try await json(.get, "/storage")
    }

    func reloadStorage() async throws -> StorageStatusView {
        try await json(.post, "/storage/reload")
    }

    func storageMounts() async throws -> StorageMountsResponse {
        try await json(.get, "/storage/mounts")
    }

    func probeStorage(_ input: StorageProbeInput) async throws -> StorageProbeView {
        try await json(.post, "/storage/probe", input: input)
    }

    func startStorageMigration(_ input: StorageMigrationInput) async throws -> StorageMigrationDetailView {
        try await json(.post, "/storage/migrations", input: input, accepting: [202])
    }

    func switchStorage(_ input: StorageSwitchInput) async throws -> StorageSwitchResponse {
        try await json(.post, "/storage/switch", input: input)
    }

    func resetStorageToDefault(_ input: StorageResetInput = .init()) async throws -> StorageSwitchResponse {
        try await json(.post, "/storage/reset-to-default", input: input)
    }

    func storageMigrations(page: Int32 = 1, pageSize: Int = 50) async throws -> Page<StorageMigrationDetailView> {
        try await json(.get, "/storage/migrations", query: pageQuery(page, pageSize))
    }

    func storageMigration(_ id: RecordID) async throws -> StorageMigrationDetailView {
        try await json(.get, recordPath("/storage/migrations", id))
    }

    func cancelStorageMigration(_ id: RecordID) async throws -> StorageMigrationDetailView {
        try await json(.post, recordPath("/storage/migrations", id, "/cancel"))
    }

    func cleanupStorageSource(_ id: RecordID, _ input: StorageCleanupInput) async throws -> StorageMigrationDetailView {
        try await json(.post, recordPath("/storage/migrations", id, "/cleanup-source"), input: input, accepting: [202])
    }
}

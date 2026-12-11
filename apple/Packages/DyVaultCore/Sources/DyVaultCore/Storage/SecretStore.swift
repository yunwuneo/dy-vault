import Foundation
import Security

public enum SecretKind: String, Sendable {
    case session
    case apiKey = "api-key"

    public func account(serverID: UUID) -> String {
        "server.\(serverID.uuidString.lowercased()).\(rawValue)"
    }
}

public protocol SecretStore: Sendable {
    func read(_ kind: SecretKind, serverID: UUID) async throws -> Data?
    func write(_ data: Data, kind: SecretKind, serverID: UUID) async throws
    func delete(_ kind: SecretKind, serverID: UUID) async throws
}

public actor InMemorySecretStore: SecretStore {
    private var values: [String: Data] = [:]

    public init() {}

    public func read(_ kind: SecretKind, serverID: UUID) -> Data? {
        values[kind.account(serverID: serverID)]
    }

    public func write(_ data: Data, kind: SecretKind, serverID: UUID) {
        values[kind.account(serverID: serverID)] = data
    }

    public func delete(_ kind: SecretKind, serverID: UUID) {
        values.removeValue(forKey: kind.account(serverID: serverID))
    }
}

public struct KeychainError: Error, Sendable {
    public let status: OSStatus
}

public actor KeychainSecretStore: SecretStore {
    private let service: String

    public init(bundleID: String) {
        service = bundleID + ".credentials"
    }

    public func read(_ kind: SecretKind, serverID: UUID) throws -> Data? {
        var query = base(kind, serverID: serverID)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var output: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &output)
        if status == errSecItemNotFound { return nil }
        try check(status)
        guard let data = output as? Data else { throw KeychainError(status: errSecDecode) }
        return data
    }

    public func write(_ data: Data, kind: SecretKind, serverID: UUID) throws {
        let query = base(kind, serverID: serverID)
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        ]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            let result = SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil)
            if result == errSecDuplicateItem {
                try check(SecItemUpdate(query as CFDictionary, attributes as CFDictionary))
            } else {
                try check(result)
            }
        } else {
            try check(status)
        }
    }

    public func delete(_ kind: SecretKind, serverID: UUID) throws {
        let status = SecItemDelete(base(kind, serverID: serverID) as CFDictionary)
        if status != errSecItemNotFound { try check(status) }
    }

    private func base(_ kind: SecretKind, serverID: UUID) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: kind.account(serverID: serverID),
            kSecAttrSynchronizable as String: false,
        ]
        #if os(macOS)
        query[kSecUseDataProtectionKeychain as String] = true
        #endif
        return query
    }

    private func check(_ status: OSStatus) throws {
        guard status == errSecSuccess else { throw KeychainError(status: status) }
    }
}

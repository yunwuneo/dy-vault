import Foundation

public typealias RecordID = Int64

public enum APICoding {
    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let field = try decoder.singleValueContainer()
            let text = try field.decode(String.self)
            if let date = parseDate(text) { return date }
            throw DecodingError.dataCorruptedError(in: field, debugDescription: "Invalid ISO-8601 timestamp")
        }
        return decoder
    }

    public static func encoder() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .custom { date, encoder in
            guard validTimestamp(date) else {
                throw EncodingError.invalidValue(date, .init(codingPath: encoder.codingPath,
                                                               debugDescription: "Timestamp is out of range"))
            }
            var field = encoder.singleValueContainer()
            try field.encode(formatDate(date))
        }
        return encoder
    }

    public static func parseDate(_ text: String) -> Date? {
        (try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(text))
            ?? (try? Date.ISO8601FormatStyle(includingFractionalSeconds: false).parse(text))
    }

    static func validTimestamp(_ date: Date) -> Bool {
        // Python datetime accepts years 1 through 9999.
        date.timeIntervalSince1970 >= -62_135_596_800 && date.timeIntervalSince1970 < 253_402_300_799.999_999
    }

    public static func formatDate(_ date: Date) -> String {
        guard validTimestamp(date) else { return "" }
        let time = date.timeIntervalSince1970
        let seconds = floor(time)
        let micros = Int(((time - seconds) * 1_000_000).rounded())
        let whole = Date(timeIntervalSince1970: seconds + (micros == 1_000_000 ? 1 : 0))
        let timestamp = whole.formatted(.iso8601)
        return String(timestamp.dropLast()) + String(format: ".%06dZ", micros % 1_000_000)
    }
}

public enum PatchField<Value: Sendable>: Sendable {
    case omitted
    case null
    case value(Value)
}

extension PatchField: Equatable where Value: Equatable {}

public extension KeyedEncodingContainer {
    mutating func encodePatch<T: Encodable & Sendable>(_ field: PatchField<T>, forKey key: Key) throws {
        switch field {
        case .omitted: break
        case .null: try encodeNil(forKey: key)
        case .value(let value): try encode(value, forKey: key)
        }
    }
}

public extension KeyedDecodingContainer {
    func decodePatch<T: Decodable & Sendable>(_ type: T.Type, forKey key: Key) throws -> PatchField<T> {
        guard contains(key) else { return .omitted }
        return try decodeNil(forKey: key) ? .null : .value(decode(type, forKey: key))
    }
}

public enum JSONValue: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case integer(Int64)
    case unsignedInteger(UInt64)
    case decimal(Decimal)
    case double(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    public init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if value.decodeNil() { self = .null }
        else if let bool = try? value.decode(Bool.self) { self = .bool(bool) }
        else if let integer = try? value.decode(Int64.self) { self = .integer(integer) }
        else if let integer = try? value.decode(UInt64.self) { self = .unsignedInteger(integer) }
        else if let decimal = try? value.decode(Decimal.self) { self = .decimal(decimal) }
        else if let double = try? value.decode(Double.self) { self = .double(double) }
        else if let string = try? value.decode(String.self) { self = .string(string) }
        else if let array = try? value.decode([JSONValue].self) { self = .array(array) }
        else { self = .object(try value.decode([String: JSONValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        switch self {
        case .null: try value.encodeNil()
        case .bool(let item): try value.encode(item)
        case .integer(let item): try value.encode(item)
        case .unsignedInteger(let item): try value.encode(item)
        case .decimal(let item): try value.encode(item)
        case .double(let item): try value.encode(item)
        case .string(let item): try value.encode(item)
        case .array(let item): try value.encode(item)
        case .object(let item): try value.encode(item)
        }
    }

    public var intValue: Int? {
        switch self {
        case .integer(let v): Int(exactly: v)
        case .unsignedInteger(let v): Int(exactly: v)
        case .double(let v): v.isFinite ? Int(v) : nil
        case .decimal(let v): NSDecimalNumber(decimal: v).intValue
        default: nil
        }
    }
}

public enum ValidationLocSegment: Codable, Equatable, Sendable {
    case key(String)
    case index(Int64)

    public init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if let index = try? value.decode(Int64.self) { self = .index(index) }
        else { self = .key(try value.decode(String.self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        switch self {
        case .key(let key): try value.encode(key)
        case .index(let index): try value.encode(index)
        }
    }
}

public struct ValidationIssue: Codable, Equatable, Sendable {
    public let loc: [ValidationLocSegment]
    public let type: String
}

public struct APIErrorDetail: Codable, Equatable, Sendable {
    public let code: String
    public let message: String
    public let details: [String: JSONValue]

    public var validationIssues: [ValidationIssue] {
        guard let issues = details["issues"], let bytes = try? APICoding.encoder().encode(issues) else { return [] }
        return (try? APICoding.decoder().decode([ValidationIssue].self, from: bytes)) ?? []
    }
}

public struct APIErrorEnvelope: Codable, Equatable, Sendable {
    public let error: APIErrorDetail
}

public enum URLValidationReason: String, Error, Sendable {
    case malformed, unsupportedScheme, invalidHost, invalidPort, forbiddenComponent, invalidPath
}

public enum DyVaultError: Error, Equatable, Sendable {
    case api(status: Int, code: String, message: String, details: [String: JSONValue], retryAfter: TimeInterval?)
    case invalidServerURL(URLValidationReason)
    case insecurePublicHTTPBlocked
    case invalidAPIKeyFormat
    case missingSavedCredential
    case missingSessionCookie
    case secureCookieOverInsecureHTTP
    case unexpectedRedirect(status: Int, targetHost: String?)
    case invalidMediaPath
    case transport(URLError.Code, redactedDescription: String)
    case decoding(redactedDescription: String)
    case clientValidation(String)
    case cancelled
}

protocol OpenWireEnum: RawRepresentable, Codable, Hashable, Sendable where RawValue == String {
    init(rawValue: String)
}

extension OpenWireEnum {
    public init(from decoder: Decoder) throws {
        self.init(rawValue: try decoder.singleValueContainer().decode(String.self))
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

extension DyVaultError {
    func decodeDetails<T: Decodable>(_ type: T.Type, code expectedCode: String, status expectedStatus: Int) -> T? {
        guard case .api(let status, let code, _, let details, _) = self,
              status == expectedStatus, code == expectedCode,
              let data = try? APICoding.encoder().encode(details) else { return nil }
        return try? APICoding.decoder().decode(type, from: data)
    }
}

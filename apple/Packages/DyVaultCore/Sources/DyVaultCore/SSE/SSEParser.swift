import Foundation

public struct SSEFrame: Equatable, Sendable {
    public let id: String?
    public let event: String
    public let data: String

    public init(id: String? = nil, event: String, data: String) {
        self.id = id
        self.event = event
        self.data = data
    }
}

public enum SSESignal: Equatable, Sendable {
    case comment
    case frame(SSEFrame)
}

public enum SSEError: Error, Equatable, Sendable {
    case oversizedFrame, invalidContentType, watchdog, ended
}

public struct SSEParser: Sendable {
    private let maxFrameBytes: Int
    private var frameBytes = 0
    private var line: [UInt8] = []
    private var pendingCR = false
    private var firstLine = true
    private var event: String?
    private var id: String?
    private var data: [String] = []

    public init(maxFrameBytes: Int = 2 * 1024 * 1024) {
        self.maxFrameBytes = maxFrameBytes
    }

    public mutating func feed(_ bytes: some Sequence<UInt8>) throws -> [SSESignal] {
        var signals: [SSESignal] = []
        for byte in bytes {
            if pendingCR {
                pendingCR = false
                if byte == 10 {
                    // The LF belongs to the previous line, not the next frame after a blank line.
                    if frameBytes > 0 {
                        frameBytes += 1
                        guard frameBytes <= maxFrameBytes else { throw SSEError.oversizedFrame }
                    }
                    continue
                }
            }
            frameBytes += 1
            guard frameBytes <= maxFrameBytes else { throw SSEError.oversizedFrame }
            if byte == 10 || byte == 13 {
                pendingCR = byte == 13
                if let signal = consumeLine() { signals.append(signal) }
                line.removeAll(keepingCapacity: true)
            } else {
                line.append(byte)
            }
        }
        return signals
    }

    private mutating func consumeLine() -> SSESignal? {
        var bytes = line[...]
        if firstLine {
            firstLine = false
            if bytes.starts(with: [0xEF, 0xBB, 0xBF]) { bytes = bytes.dropFirst(3) }
        }
        if bytes.isEmpty {
            defer {
                event = nil
                data.removeAll(keepingCapacity: true)
                frameBytes = 0
            }
            guard let event, !event.isEmpty, !data.isEmpty else { return nil }
            return .frame(.init(id: id, event: event, data: data.joined(separator: "\n")))
        }
        if bytes.first == 58 {
            if event == nil && data.isEmpty { frameBytes = 0 }
            return .comment
        }
        let colon = bytes.firstIndex(of: 58) ?? bytes.endIndex
        let field = String(decoding: bytes[..<colon], as: UTF8.self)
        var value = bytes[colon...].dropFirst()
        if value.first == 32 { value = value.dropFirst() }
        switch field {
        case "id":
            if !value.contains(0) { id = String(decoding: value, as: UTF8.self) }
        case "event": event = String(decoding: value, as: UTF8.self)
        case "data": data.append(String(decoding: value, as: UTF8.self))
        default: break
        }
        return nil
    }
}

import Foundation

public struct ClockProvider: Sendable {
    public let now: @Sendable () -> Date
    public let sleep: @Sendable (Duration) async throws -> Void

    public var monotonic: @Sendable () -> Duration

    public init(now: @escaping @Sendable () -> Date = { Date() },
                sleep: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
                monotonic: (@Sendable () -> Duration)? = nil) {
        self.now = now
        self.sleep = sleep
        let start = ContinuousClock.now
        self.monotonic = monotonic ?? { start.duration(to: .now) }
    }
}

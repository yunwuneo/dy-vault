#if os(iOS)
import AVFAudio
import os
import SwiftUI

private final class AudioSessionWorker: Sendable {
    private let queue = DispatchQueue(label: "com.dyvault.audio-session", qos: .userInitiated)
    private let desired = OSAllocatedUnfairLock(initialState: false)
    private let applied = OSAllocatedUnfairLock<Bool?>(initialState: nil)

    func schedule(audible: Bool) {
        desired.withLock { $0 = audible }
        queue.async { [self] in
            let target = desired.withLock { $0 }
            let previous = applied.withLock { $0 }
            guard previous != target else { return }
            let session = AVAudioSession.sharedInstance()
            if target {
                try? session.setCategory(.playback, mode: .moviePlayback)
                try? session.setActive(true)
            } else {
                try? session.setActive(false, options: .notifyOthersOnDeactivation)
                try? session.setCategory(.ambient)
            }
            applied.withLock { $0 = target }
        }
    }
}

@MainActor
private final class WorkAudioSession {
    static let shared = WorkAudioSession()
    private var owners: Set<UUID> = []
    private let worker = AudioSessionWorker()

    func setAudible(_ audible: Bool, owner: UUID) {
        let wasAudible = !owners.isEmpty
        if audible { owners.insert(owner) } else { owners.remove(owner) }
        let nowAudible = !owners.isEmpty
        guard wasAudible != nowAudible else { return }
        worker.schedule(audible: nowAudible)
    }
}

struct WorkAudioSessionModifier: ViewModifier {
    let audible: Bool
    let pause: () -> Void
    @State private var owner = UUID()

    func body(content: Content) -> some View {
        content
            .onChange(of: audible, initial: true) { _, value in
                WorkAudioSession.shared.setAudible(value, owner: owner)
            }
            .onDisappear { WorkAudioSession.shared.setAudible(false, owner: owner) }
            .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { event in
                if event.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
                    pause()
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.routeChangeNotification)) { event in
                if event.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt == AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue {
                    pause()
                }
            }
    }
}
#endif

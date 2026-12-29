#if os(iOS)
import AVFAudio
import os
import SwiftUI

private final class AudioSessionWorker: Sendable {
    private let queue = DispatchQueue(label: "com.dyvault.audio-session", qos: .userInitiated)
    private let state = OSAllocatedUnfairLock(initialState: State())

    private struct State: Sendable {
        var desired = false
        var applied: Bool?
        var generation: UInt64 = 0
    }

    func schedule(audible: Bool) {
        let token = state.withLock { s -> UInt64 in
            s.desired = audible
            s.generation &+= 1
            return s.generation
        }

        if audible {
            queue.async { [self] in
                applyIfNeeded(target: true, token: token)
            }
        } else {
            // Debounce deactivation so brief scroll settles between works do not thrash CoreAudio HAL and silence BGM.
            queue.asyncAfter(deadline: .now() + .milliseconds(350)) { [self] in
                applyIfNeeded(target: false, token: token)
            }
        }
    }

    private func applyIfNeeded(target: Bool, token: UInt64) {
        let shouldApply = state.withLock { s -> Bool in
            guard s.generation == token, s.desired == target, s.applied != target else { return false }
            s.applied = target
            return true
        }
        guard shouldApply else { return }
        let session = AVAudioSession.sharedInstance()
        if target {
            try? session.setCategory(.playback, mode: .moviePlayback)
            try? session.setActive(true)
        } else {
            try? session.setActive(false, options: .notifyOthersOnDeactivation)
            try? session.setCategory(.ambient)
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

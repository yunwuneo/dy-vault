#if os(iOS)
import AVFAudio
import SwiftUI

@MainActor
private final class WorkAudioSession {
    static let shared = WorkAudioSession()
    private var owners: Set<UUID> = []

    func setAudible(_ audible: Bool, owner: UUID) {
        let wasAudible = !owners.isEmpty
        if audible { owners.insert(owner) } else { owners.remove(owner) }
        guard wasAudible != !owners.isEmpty else { return }
        let session = AVAudioSession.sharedInstance()
        if !owners.isEmpty {
            try? session.setCategory(.playback, mode: .moviePlayback)
            try? session.setActive(true)
        } else {
            try? session.setActive(false, options: .notifyOthersOnDeactivation)
            try? session.setCategory(.ambient)
        }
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

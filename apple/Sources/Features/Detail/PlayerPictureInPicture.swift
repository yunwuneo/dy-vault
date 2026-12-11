@preconcurrency import AVKit
import SwiftUI

@MainActor @Observable
final class PlayerPictureInPicture: NSObject, AVPictureInPictureControllerDelegate {
    private(set) var possible = false
    private(set) var active = false
    private var starting = false
    @ObservationIgnored private var controller: AVPictureInPictureController?
    @ObservationIgnored private var readiness: NSKeyValueObservation?

    var keepsPlaybackActive: Bool { active || starting }

    func attach(_ layer: AVPlayerLayer) {
        guard AVPictureInPictureController.isPictureInPictureSupported(), controller?.playerLayer !== layer else { return }
        detach()
        guard let controller = AVPictureInPictureController(playerLayer: layer) else { return }
        self.controller = controller
        controller.delegate = self
        let id = ObjectIdentifier(controller)
        readiness = controller.observe(\.isPictureInPicturePossible, options: [.initial, .new]) { [weak self] _, value in
            let ready = value.newValue == true
            Task { @MainActor in
                guard let current = self?.controller, ObjectIdentifier(current) == id else { return }
                self?.possible = ready
            }
        }
    }

    func toggle() {
        guard let controller else { return }
        if active { controller.stopPictureInPicture() }
        else if possible && !starting {
            starting = true
            controller.startPictureInPicture()
        }
    }

    func detach(from layer: AVPlayerLayer? = nil) {
        if let layer, controller?.playerLayer !== layer { return }
        controller?.stopPictureInPicture()
        controller?.delegate = nil
        controller = nil
        readiness?.invalidate()
        readiness = nil
        active = false
        possible = false
        starting = false
    }

    nonisolated func pictureInPictureControllerDidStartPictureInPicture(_ controller: AVPictureInPictureController) {
        updateActive(true, controller: ObjectIdentifier(controller))
    }

    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController,
                                                failedToStartPictureInPictureWithError error: any Error) {
        updateActive(false, controller: ObjectIdentifier(controller))
    }

    nonisolated func pictureInPictureControllerDidStopPictureInPicture(_ controller: AVPictureInPictureController) {
        updateActive(false, controller: ObjectIdentifier(controller))
    }

    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController,
                                                restoreUserInterfaceForPictureInPictureStopWithCompletionHandler completion: @escaping (Bool) -> Void) {
        completion(true)
    }

    private nonisolated func updateActive(_ value: Bool, controller id: ObjectIdentifier) {
        Task { @MainActor in
            guard let controller, ObjectIdentifier(controller) == id else { return }
            active = value
            starting = false
        }
    }
}

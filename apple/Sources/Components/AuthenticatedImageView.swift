import DyVaultCore
import SwiftUI

struct AuthenticatedImageView: View {
    @Environment(\.displayScale) private var scale
    let session: VaultSession
    let path: String?
    var contentMode: ContentMode = .fill
    var fallbackPath: String?
    var transparentBackground = false
    var showsPlaceholder = true

    var body: some View {
        GeometryReader { geometry in
            let pixels = max(geometry.size.width, geometry.size.height) * scale
            ImageContent(
                cache: session.images,
                path: path,
                fallbackPath: fallbackPath,
                bucket: pixels <= 360 ? .thumb : pixels <= 720 ? .card : .stage,
                contentMode: contentMode,
                transparentBackground: transparentBackground, showsPlaceholder: showsPlaceholder
            )
            .id(ImageIdentity(server: session.profile.id, instance: session.sessionInstanceID,
                              epoch: session.authEpoch, path: path, fallback: fallbackPath))
        }
        .accessibilityHidden(true)
    }

    private struct ImageIdentity: Hashable {
        let server: UUID
        let instance: UUID
        let epoch: UInt64
        let path: String?
        let fallback: String?
    }

    private struct ImageContent: View {
        @Environment(\.accessibilityReduceMotion) private var reduceMotion
        @State private var image: DecodedImage?
        @State private var failed = false
        let cache: AuthenticatedImageCache
        let path: String?
        let fallbackPath: String?
        let bucket: ImageSizeBucket
        let contentMode: ContentMode
        let transparentBackground: Bool
        let showsPlaceholder: Bool

        var body: some View {
            Color.clear.overlay {
                ZStack {
                    if !transparentBackground { VaultColors.mediaPlaceholder }
                    if let image {
                        Image(decorative: image.cgImage, scale: 1, orientation: .up)
                            .resizable()
                            .aspectRatio(contentMode: contentMode)
                            .transition(.opacity)
                    } else if showsPlaceholder {
                        Image(systemName: failed ? "photo.badge.exclamationmark" : "photo")
                            .foregroundStyle(VaultColors.textTertiary)
                    }
                }
            }
            .clipped()
            .task(id: bucket) {
                failed = false
                let candidates = [path, fallbackPath == path ? nil : fallbackPath].compactMap { $0 }
                for candidate in candidates {
                    do {
                        let decoded = try await cache.image(path: candidate, bucket: bucket)
                        try Task.checkCancellation()
                        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.22)) { image = decoded }
                        return
                    } catch {
                        if Task.isCancelled { return }
                    }
                }
                failed = !candidates.isEmpty
            }
        }
    }
}

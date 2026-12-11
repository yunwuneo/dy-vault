import DyVaultCore
import SwiftUI

struct CreatorAvatarView: View {
    enum Source: Equatable, Hashable {
        case archived(path: String?)
        case externalPreview(url: String?)
    }

    let session: VaultSession
    let source: Source
    let nickname: String
    var size: CGFloat = 40
    @State private var preview: Preview?
    private var identity: PreviewIdentity {
        .init(source: source, sessionID: session.sessionInstanceID, epoch: session.authEpoch)
    }


    var body: some View {
        Circle().fill(VaultColors.accentSoft)
            .overlay {
                Text(nickname.trimmingCharacters(in: .whitespacesAndNewlines).first.map(String.init) ?? "·")
                    .font(.system(size: size * 0.42, weight: .semibold))
                    .foregroundStyle(VaultColors.accentText)
            }
            .overlay {
                switch source {
                case .archived(let path):
                    AuthenticatedImageView(session: session, path: path, transparentBackground: true, showsPlaceholder: false)
                case .externalPreview:
                    if let preview, preview.identity == identity {
                        Image(decorative: preview.image.cgImage, scale: 1).resizable().scaledToFill()
                    }
                }
            }
            .frame(width: size, height: size)
            .clipShape(Circle())
            .task(id: identity) {
                await loadPreview(identity)
            }
            .accessibilityHidden(true)
    }

    private struct PreviewIdentity: Hashable {
        let source: Source
        let sessionID: UUID
        let epoch: UInt64
    }

    private struct Preview {
        let identity: PreviewIdentity
        let image: DecodedImage
    }

    private func loadPreview(_ key: PreviewIdentity) async {
        preview = nil
        guard case .externalPreview(let url?) = key.source,
              let image = try? await session.externalPreviews.image(url),
              !Task.isCancelled, identity == key else { return }
        preview = .init(identity: key, image: image)
    }
}

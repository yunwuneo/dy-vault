import DyVaultCore
import SwiftUI

struct ImmersiveItemView: View {
    @AppStorage(ImmersivePreferences.fillKey) private var smartFill = false
    let workspace: VaultWorkspace
    let work: WorkSummary
    let detail: WorkDetail?
    let active: Bool
    let failed: Bool
    @Binding var slide: Int
    @Binding var zoom: CGFloat
    let controls: MediaStageControls
    let showRaw: (RawVariant) -> Void
    let tap: () -> Void
    var onSwipePastEnd: (() -> Void)? = nil
    let retry: () -> Void

    var body: some View {
        MediaStageView(workspace: workspace, summary: work, detail: detail, immersive: true, active: active, smartFill: smartFill,
                       slideIndex: $slide, zoom: $zoom, controls: controls, showRaw: showRaw, tap: tap,
                       onSwipePastEnd: onSwipePastEnd)
            .background(.black)
            .overlay {
                if active && failed && detail == nil {
                    VStack(alignment: .leading, spacing: 8) {
                        Label("无法载入作品详情", systemImage: "exclamationmark.circle").font(.headline)
                        Button("重新加载", action: retry).buttonStyle(.bordered)
                    }.modifier(StageFallbackCard(immersive: true))
                }
            }
            .accessibilityHidden(!active)
    }
}

import DyVaultCore
import SwiftUI

struct StoragePathCheckCard: View {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var contrast
    let probe: StorageProbeView
    let input: String
    let mode: StorageMigrationMode
    var stale = false

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Label(title, systemImage: stale ? "arrow.clockwise" : usable ? "checkmark.circle" : "exclamationmark.circle")
                .font(.headline)
                .foregroundStyle(stale ? VaultColors.textSecondary : usable ? VaultColors.okText : VaultColors.dangerText)
            if let path = probe.path, path != input {
                VStack(alignment: .leading, spacing: 4) {
                    Text("将使用").font(.caption)
                    StoragePathView(path: path, wrap: true)
                }
            }
            if probe.valid {
                ForEach(Array(StoragePresentation.checks(probe, mode: mode).enumerated()), id: \.offset) { _, item in
                    Label(item.title, systemImage: item.icon).foregroundStyle(item.tone.text)
                }
                ForEach(Array(Set(probe.warnings)).sorted(), id: \.self) { code in
                    Label(StoragePresentation.error(code, code), systemImage: "exclamationmark.triangle")
                        .foregroundStyle(VaultColors.warnText)
                }
            } else {
                Text(StoragePresentation.error(probe.errorCode, probe.errorMessage ?? "目标路径未通过检测。"))
                    .foregroundStyle(VaultColors.dangerText)
            }
        }
        .font(.subheadline)
        .padding(VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard()
        .opacity(stale && !reduceTransparency && contrast != .increased ? 0.72 : 1)
        .overlay {
            if stale {
                RoundedRectangle(cornerRadius: VaultRadius.xl)
                    .strokeBorder(VaultColors.borderStrong, style: .init(lineWidth: contrast == .increased ? 2 : 1, dash: [5, 4]))
                    .allowsHitTesting(false)
            }
        }
    }

    private var usable: Bool { probe.isUsable(for: mode) }
    private var title: String {
        if stale { return "检测条件已修改，请重新检测" }
        return usable ? "路径可用" : "无法使用此路径"
    }
}

import DyVaultCore
import SwiftUI

struct StorageUnavailableNoticeView: View {
    let storage: StorageStatusView
    let router: VaultRouter
    let recheckDisabled: Bool
    let operationActive: Bool
    let recheck: () -> Void
    let change: () -> Void
    let reset: () -> Void

    var body: some View {
        let status = StoragePresentation.health(storage.health)
        VStack(alignment: .leading, spacing: 10) {
            Label(status.title, systemImage: status.icon).font(.headline).foregroundStyle(status.tone.text)
            StoragePathView(path: storage.configuredPath, wrap: true, external: storage.isExternalStorage,
                            copyable: true, router: router)
            Text(StoragePresentation.error(storage.healthCode, storage.healthMessage ?? "请检查媒体库的挂载状态与目录权限。"))
                .font(.subheadline)
            VaultFlowLayout(spacing: 12) {
                Button("重新检测", systemImage: "arrow.clockwise", action: recheck).disabled(recheckDisabled)
                Button("更换存储位置", action: change).disabled(operationActive)
                if storage.isExternalStorage { Button("恢复默认路径", action: reset).disabled(operationActive) }
            }
            DockerMountHintView(router: router)
        }
        .padding(VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard(fill: status.tone.fill)
    }
}

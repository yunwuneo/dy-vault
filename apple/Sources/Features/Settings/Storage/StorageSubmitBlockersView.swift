import DyVaultCore
import SwiftUI

struct StorageSubmitBlockersView: View {
    let blockers: StorageBlockersView
    let router: VaultRouter
    var requireDiscard = false
    @Binding var discard: Bool
    var onNavigate: () -> Void = {}

    var body: some View {
        if blockers.hasActiveTasks || requireDiscard || !blockers.stagedUploadBatches.isEmpty {
            ConsolePanel(title: "提交前需处理") {
                if blockers.activeSyncJobs > 0 || blockers.activeDownloadTasks > 0 {
                    if blockers.activeSyncJobs > 0 {
                        Label("\(blockers.activeSyncJobs.formatted()) 个同步任务仍在运行", systemImage: "arrow.trianglehead.2.clockwise")
                    }
                    if blockers.activeDownloadTasks > 0 {
                        Label("\(blockers.activeDownloadTasks.formatted()) 个下载任务仍在运行", systemImage: "arrow.down.circle")
                    }
                    Button("前往任务台") { onNavigate(); router.openJobs(.activeDownloads) }
                }
                if blockers.activeImportBatches > 0 {
                    Label("\(blockers.activeImportBatches.formatted()) 个导入批次仍在运行", systemImage: "tray.and.arrow.down")
                }
                if requireDiscard || !blockers.stagedUploadBatches.isEmpty {
                    let count = blockers.stagedUploadBatches.count
                    Toggle(count > 0 ? "我确认放弃 \(count.formatted()) 个暂存上传批次" : "我确认放弃暂存上传批次",
                           isOn: $discard)
                }
                if blockers.activeImportBatches > 0 || requireDiscard || !blockers.stagedUploadBatches.isEmpty {
                    Button("查看导入") { onNavigate(); router.navigate(.imports) }
                }
            }
            .font(.subheadline)
        }
    }
}

extension StorageBlockersView {
    var hasActiveTasks: Bool { activeSyncJobs > 0 || activeDownloadTasks > 0 || activeImportBatches > 0 }
}

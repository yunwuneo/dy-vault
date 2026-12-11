import DyVaultCore
import SwiftUI

struct StorageOverviewCard: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    let storage: StorageStatusView
    let workspace: VaultWorkspace
    let formOpen: Bool
    let toggleForm: () -> Void
    let reset: () -> Void

    private var reserve: Int64? { workspace.settings.map { $0.minFreeDiskMB * 1_048_576 } }

    var body: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.md) {
            ViewThatFits(in: .horizontal) {
                if !typeSize.isAccessibilitySize {
                    HStack(alignment: .top, spacing: VaultSpacing.md) {
                        library.frame(minWidth: 285, maxWidth: .infinity)
                        data.frame(minWidth: 240, maxWidth: .infinity)
                    }
                }
                VStack(spacing: VaultSpacing.md) { library; data }
            }
            if !workspace.storageOperationActive {
                VaultFlowLayout(spacing: 12) {
                    Button(formOpen ? "收起存储位置设置" : "更换存储位置", action: toggleForm)
                    if storage.isExternalStorage { Button("恢复默认路径…", action: reset) }
                    Button("预留阈值在「同步与下载」中调整 →") {
                        workspace.router.openSettings(.section(.downloads))
                    }.buttonStyle(.borderless)
                }
            }
        }
    }

    private var library: some View {
        ConsolePanel(title: "媒体库") {
            VaultFlowLayout {
                StatusBadge(storage.isExternalStorage ? .init("外部存储", .ok, "externaldrive")
                            : .init("默认路径", .neutral, "internaldrive"))
                StatusBadge(StoragePresentation.health(storage.health))
            }
            StoragePathView(path: storage.configuredPath, wrap: true, copyable: true, router: workspace.router)
            if let actual = storage.library.root, actual != storage.configuredPath {
                LabeledContent("实际位置") { StoragePathView(path: actual, wrap: true) }
            }
            if let mount = storage.mountPoint {
                LabeledContent("挂载点") { StoragePathView(path: mount, wrap: true) }
            }
            if let fs = storage.fsType { LabeledContent("文件系统", value: fs) }
            VaultFlowLayout {
                if storage.isNetworkFS == true { StatusBadge(.init("网络存储", .warn, "network")) }
                if storage.supportsHardlink == true { StatusBadge(.init("支持硬链接", .ok, "link")) }
            }
            if storage.health == .offline || workspace.stats?.storageStatus == .offline {
                Text("容量信息不可用").foregroundStyle(VaultColors.textSecondary)
            } else {
                StorageVolumeMeter(total: storage.libraryDisk.totalBytes, used: storage.libraryDisk.usedBytes,
                                   free: storage.libraryDisk.freeBytes, media: storage.mediaTotalBytes, reserve: reserve)
            }
            Divider()
            LabeledContent("作品", value: storage.worksCount.formatted())
            LabeledContent("媒体文件", value: storage.mediaFilesCount.formatted())
            LabeledContent("媒体总大小", value: VaultFormat.bytes(storage.mediaTotalBytes))
        }
    }

    private var data: some View {
        ConsolePanel(title: "数据库与密钥") {
            StoragePathView(path: "/data", copyable: true, router: workspace.router)
            Text("固定在服务端本地数据卷").font(.subheadline).foregroundStyle(VaultColors.textSecondary)
            if let fs = storage.dataFSType { LabeledContent("文件系统", value: fs) }
            StorageVolumeMeter(total: storage.data.totalBytes, used: storage.data.usedBytes,
                               free: storage.data.freeBytes, reserve: reserve)
            if storage.sameFilesystemAsData == true {
                Label("与媒体库位于同一文件系统", systemImage: "link").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
        }
    }
}

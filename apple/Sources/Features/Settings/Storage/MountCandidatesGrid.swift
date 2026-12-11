import DyVaultCore
import SwiftUI

struct MountCandidatesGrid: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var availableWidth: CGFloat = 0
    let mounts: [StorageMountCandidateView]
    let selected: String?
    let requiredBytes: Double?
    let select: (StorageMountCandidateView) -> Void

    var body: some View {
        if mounts.isEmpty {
            Text("未检测到额外挂载点。可直接输入容器内路径，或先在 Docker 中挂载外部硬盘。")
                .font(.subheadline).foregroundStyle(VaultColors.textSecondary)
        } else {
            VStack(alignment: .leading, spacing: 8) {
                Text("检测到的挂载点").font(.subheadline.weight(.semibold))
                let columns = availableWidth >= 530 && !typeSize.isAccessibilitySize ? 2 : 1
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: columns),
                          alignment: .leading, spacing: 10) {
                    ForEach(mounts, id: \.path) { mount in
                        candidate(mount)
                    }
                }
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { availableWidth = $0 }
        }
    }

    private func candidate(_ mount: StorageMountCandidateView) -> some View {
        let checked = selected == mount.path
        return Button {
            select(mount)
        } label: {
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .top) {
                    Image(systemName: checked ? "checkmark.circle.fill" : "circle")
                    StoragePathView(path: mount.path, compact: !typeSize.isAccessibilitySize, wrap: typeSize.isAccessibilitySize,
                                    external: true)
                    Spacer(minLength: 0)
                }
                VaultFlowLayout {
                    Text(mount.fsType).font(.caption).foregroundStyle(VaultColors.textSecondary)
                    if mount.isCurrent { StatusBadge(.init("当前所在", .neutral, "location")) }
                    if mount.readOnly { StatusBadge(.init("只读", .warn, "lock")) }
                    else if !mount.writableHint { StatusBadge(.init("不可写", .warn, "lock")) }
                    if mount.isNetworkFS { StatusBadge(.init("网络存储", .warn, "network")) }
                    if let requiredBytes, let free = mount.freeBytes, Double(free) < requiredBytes {
                        StatusBadge(.init("迁移空间不足", .warn, "exclamationmark.triangle"))
                    }
                }
                StorageVolumeMeter(total: mount.totalBytes, used: mount.usedBytes, free: mount.freeBytes, compact: true)
                if checked, mount.isSameFSAsCurrent == true {
                    Text("与当前媒体库位于同一文件系统").font(.caption)
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vaultCard(radius: VaultRadius.md, fill: checked ? VaultColors.accentSoft : VaultColors.vaultCard)
        }
        .buttonStyle(.plain)
        .disabled(mount.readOnly || !mount.writableHint)
        .accessibilityAddTraits(checked ? [.isSelected] : [])
    }
}

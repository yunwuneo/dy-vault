import SwiftUI

struct DockerMountHintView: View {
    let router: VaultRouter
    @State private var expanded: Bool

    init(router: VaultRouter, expanded: Bool = false) {
        self.router = router
        _expanded = State(initialValue: expanded)
    }

    private static let example = """
    services:
      dy-vault:
        volumes:
          - ./data:/data
          - ./library:/library
          - /mnt/archive:/mnt/archive
    """

    var body: some View {
        DisclosureGroup("Docker 挂载说明", isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: 8) {
                Text("在 docker-compose.yml 中添加外接存储卷并重建容器，然后填写容器内的目标路径。")
                Text(Self.example).font(.caption.monospaced()).textSelection(.enabled)
                Button("复制卷映射示例", systemImage: "document.on.document") {
                    copyWorkText(Self.example)
                    router.notify("已复制卷映射示例")
                }
                Text("请确认服务端 UID/GID 具备目录读写权限。数据库与密钥所在的 /data 必须位于本地文件系统。")
                    .foregroundStyle(VaultColors.textSecondary)
            }
            .font(.subheadline)
            .padding(.vertical, 6)
        }
    }
}

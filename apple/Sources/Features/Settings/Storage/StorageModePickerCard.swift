import DyVaultCore
import SwiftUI

struct StorageMigrationOptions: Equatable {
    var sourcePolicy: StorageSourcePolicy = .keepSource
    var conflictPolicy: StorageConflictPolicy = .abort
    var verifyReadback = true
    var allowMissing = false
}

struct StorageModePickerCard: View {
    let health: StorageHealth
    let probe: StorageProbeView?
    @Binding var mode: StorageMigrationMode
    @Binding var options: StorageMigrationOptions

    var body: some View {
        ConsolePanel(title: "更换方式") {
            Picker("更换方式", selection: $mode) {
                Text("迁移已有视频并切换").tag(StorageMigrationMode.migrate)
                Text("仅切换存储路径（不迁移）").tag(StorageMigrationMode.switchOnly)
            }
            .labelsHidden()
            .disabled(health == .offline)
            if health == .offline {
                Text("源媒体库不可访问，可以切换路径或恢复默认路径。")
                    .font(.subheadline).foregroundStyle(VaultColors.warnText)
            }
            if mode == .migrate {
                Picker("源文件处理", selection: $options.sourcePolicy) {
                    Text("保留源文件作为备份").tag(StorageSourcePolicy.keepSource)
                    Text("切换后删除已校验的源文件").tag(StorageSourcePolicy.deleteSource)
                }
                .disabled(health != .online)
                if health == .readOnly {
                    Label("源媒体库为只读，迁移时将保留源文件。", systemImage: "lock")
                        .font(.subheadline).foregroundStyle(VaultColors.warnText)
                }
                DisclosureGroup("高级选项") {
                    VStack(alignment: .leading, spacing: 10) {
                        Toggle("复制后回读校验", isOn: $options.verifyReadback)
                        Picker("遇到冲突文件", selection: $options.conflictPolicy) {
                            Text("停止迁移").tag(StorageConflictPolicy.abort)
                            Text("跳过冲突文件").tag(StorageConflictPolicy.skip)
                        }
                        Toggle("允许源文件缺失", isOn: $options.allowMissing)
                    }.padding(.top, 8)
                }
            } else if let probe, probe.valid {
                let impact = switchImpact(probe: probe)
                StorageMessage(message: impact.message, tone: impact.tone,
                               icon: impact.risky ? "exclamationmark.triangle" : "info.circle")
            }
        }
    }
}

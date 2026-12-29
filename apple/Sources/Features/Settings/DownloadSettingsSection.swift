import DyVaultCore
import SwiftUI

struct DownloadSettingsSection: View {
    let workspace: VaultWorkspace
    @State private var original: Draft?
    @State private var draft: Draft?
    @State private var advanced = false
    @State private var loading = false
    @State private var saving = false
    @State private var issue: String?

    var body: some View {
        Form {
            GlobalBannersView(workspace: workspace).listRow
            if let draft, let original {
                settingsFields(draft, original: original)
            } else if loading || issue == nil {
                ProgressView("正在载入运行时设置…")
            }
            if let issue {
                VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                    if draft == nil { Button("重新载入") { Task { await load() } } }
                }
            }
        }
        .formStyle(.grouped)
        .disabled(saving)
        .task { await load() }
        .refreshable { await load() }
    }

    @ViewBuilder private func settingsFields(_ draft: Draft, original: Draft) -> some View {
        let dirty = draft != original
        let errors = validation(draft)
        Section("常用设置") {
            number(.downloadConcurrency)
            number(.maxVideoSizeMB)
            number(.minFreeDiskMB)
            Button("管理存储位置与迁移 →") { workspace.router.openSettings(.storage(.overview)) }
            if let stats = workspace.stats {
                let library = stats.storageStatus == .offline || workspace.storageOffline
                    ? "媒体库不可访问" : "媒体库可用 \(VaultFormat.bytes(stats.libraryFreeBytes))"
                Text("\(library) · /data 可用 \(VaultFormat.bytes(stats.dataFreeBytes))")
                    .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            Toggle("下载失败自动重试", isOn: flag(\.autoRetry))
            Toggle("保存作者头像快照", isOn: flag(\.authorAvatar))
            Toggle("额外保存独立音轨", isOn: flag(\.audioTrack))
            Toggle("将点赞/收藏同步到抖音", isOn: flag(\.interactionUpstreamSync))
            Text(draft.interactionUpstreamSync
                 ? "已开启向抖音写回点赞/收藏：操作仍存在的作品时会请求抖音写接口，大概率触发平台风控或验证导致失效，请谨慎开启。"
                 : "默认关闭：在 ReDou 内点赞或收藏仅本地保存，不影响正常同步时从抖音拉取账号已有的点赞与收藏状态。")
                .font(.caption)
                .foregroundStyle(draft.interactionUpstreamSync ? VaultColors.warnText : VaultColors.textSecondary)
        }
        DisclosureGroup("高级采集与风控参数", isExpanded: Binding(
            get: { advanced || !errors.isEmpty },
            set: { if $0 || errors.isEmpty { advanced = $0 } }
        )) {
            Group {
                advancedGroup("采集节拍与分页预算", fields: [.requestDelayMinSec, .requestDelayMaxSec,
                    .jitterMinutes, .incrementalStopThreshold, .backfillMaxPagesPerRun, .deepMaxPagesSafetyLimit])
                advancedGroup("多账号同步与全局限速", fields: [.maxConcurrentSyncAccounts, .accountSyncStaggerSec,
                    .globalRequestDelayMinSec, .globalRequestDelayMaxSec])
                if (Int(draft.numbers[.maxConcurrentSyncAccounts, default: ""]) ?? 1) > 1 {
                    Text("并行同步会增加请求密度，建议保留账号错峰和全局延迟。")
                        .font(.caption).foregroundStyle(VaultColors.warnText)
                }
                advancedGroup("其他资产", fields: [.maxOtherAssetSizeMB])
                advancedGroup("自动重试退避", fields: [.downloadMaxAttempts, .downloadRetryBaseDelaySec, .downloadRetryMaxDelaySec])
                Text(retryPreview(draft)).vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            .padding(.vertical, 4)
        }
        Section {
            if !errors.isEmpty {
                ForEach(errors, id: \.self) { Text($0).font(.caption).foregroundStyle(VaultColors.dangerText) }
            } else if dirty {
                Text("存在未保存的更改").font(.caption).foregroundStyle(VaultColors.warnText)
            }
            Button("恢复推荐默认值") { self.draft = Draft(); advanced = true }
            if dirty { Button("还原更改") { self.draft = original } }
            Button(saving ? "正在保存…" : "保存全局设置", systemImage: "checkmark") { save() }
                .buttonStyle(.borderedProminent).disabled(!dirty || !errors.isEmpty || loading || saving)
        }
        .onChange(of: errors) { _, errors in
            if !errors.isEmpty { advanced = true }
        }
    }

    private func advancedGroup(_ title: String, fields: [NumberField]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.subheadline.weight(.semibold))
            ForEach(fields, id: \.self) { number($0) }
        }
    }

    @ViewBuilder private func number(_ field: NumberField) -> some View {
        let value = Binding(get: { draft?.numbers[field] ?? "" }, set: { draft?.numbers[field] = $0 })
        if field == .downloadConcurrency || field == .maxConcurrentSyncAccounts {
            Picker(field.title, selection: value) {
                ForEach(1...4, id: \.self) { Text(String($0)).tag(String($0)) }
            }.pickerStyle(.segmented)
            Text(field.title).font(.caption).foregroundStyle(VaultColors.textSecondary)
        } else {
            LabeledContent(field.title) {
                TextField(field.title, text: value)
                    .labelsHidden().monospacedDigit()
                    .multilineTextAlignment(.trailing)
                    #if os(iOS)
                    .keyboardType(field.decimal ? .decimalPad : .numberPad)
                    #endif
            }
        }
    }

    private func flag(_ path: WritableKeyPath<Draft, Bool>) -> Binding<Bool> {
        Binding(get: { draft?[keyPath: path] ?? false }, set: { draft?[keyPath: path] = $0 })
    }

    private func validation(_ draft: Draft) -> [String] {
        var errors = NumberField.allCases.compactMap { field -> String? in
            field.isValid(draft.numbers[field, default: ""]) ? nil : "\(field.title)超出允许范围（\(field.rangeLabel)）。"
        }
        let pairs: [(NumberField, NumberField, String)] = [
            (.requestDelayMinSec, .requestDelayMaxSec, "单账号请求延迟"),
            (.globalRequestDelayMinSec, .globalRequestDelayMaxSec, "全局请求延迟"),
            (.downloadRetryBaseDelaySec, .downloadRetryMaxDelaySec, "重试退避")
        ]
        for (min, max, title) in pairs {
            let lower = draft.numbers[min, default: ""]
            let upper = draft.numbers[max, default: ""]
            if min.isValid(lower), max.isValid(upper),
               let lowerValue = NumberField.parseDecimal(lower), let upperValue = NumberField.parseDecimal(upper),
               lowerValue > upperValue {
                errors.append("\(title)的最大值必须大于或等于最小值。")
            }
        }
        return errors
    }

    private func retryPreview(_ draft: Draft) -> String {
        guard draft.autoRetry else { return "自动重试已关闭。" }
        guard let attempts = Int(draft.numbers[.downloadMaxAttempts, default: ""]), (1...10).contains(attempts),
              let base = Int64(draft.numbers[.downloadRetryBaseDelaySec, default: ""]), (10...86_400).contains(base),
              let maxDelay = Int64(draft.numbers[.downloadRetryMaxDelaySec, default: ""]), (base...604_800).contains(maxDelay)
        else { return "请先填写有效的退避参数。" }
        guard attempts > 1 else { return "仅尝试一次，无自动重试。" }
        let examples = (0..<(attempts - 1)).map { offset in
            let delay = min(maxDelay, base * (1 << offset))
            return Duration.seconds(delay).formatted(.units(allowed: [.days, .hours, .minutes, .seconds], width: .abbreviated))
        }
        return "退避示例 · " + examples.joined(separator: " → ") + "（实际时间含抖动）"
    }

    private func load() async {
        guard !loading, !saving else { return }
        loading = true
        issue = nil
        defer { loading = false }
        do {
            let result = Draft(try await workspace.session.api.settings())
            guard !Task.isCancelled, !saving else { return }
            if let draft, let original {
                var updated = result
                for field in NumberField.allCases where draft.numbers[field] != original.numbers[field] {
                    updated.numbers[field] = draft.numbers[field]
                }
                if draft.autoRetry != original.autoRetry { updated.autoRetry = draft.autoRetry }
                if draft.authorAvatar != original.authorAvatar { updated.authorAvatar = draft.authorAvatar }
                if draft.audioTrack != original.audioTrack { updated.audioTrack = draft.audioTrack }
                if draft.interactionUpstreamSync != original.interactionUpstreamSync {
                    updated.interactionUpstreamSync = draft.interactionUpstreamSync
                }
                self.draft = updated
            } else {
                draft = result
            }
            original = result
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
    }

    private func save() {
        guard !loading, !saving, let draft, let original, draft != original, validation(draft).isEmpty else { return }
        var input = RuntimeSettingsPatch()
        for field in NumberField.allCases {
            let value = draft.numbers[field, default: ""]
            if value != original.numbers[field] { field.write(value, to: &input) }
        }
        if draft.autoRetry != original.autoRetry { input.downloadAutoRetryEnabled = draft.autoRetry }
        if draft.authorAvatar != original.authorAvatar { input.downloadAuthorAvatar = draft.authorAvatar }
        if draft.audioTrack != original.audioTrack { input.downloadVideoAudioTrack = draft.audioTrack }
        if draft.interactionUpstreamSync != original.interactionUpstreamSync {
            input.interactionUpstreamSyncEnabled = draft.interactionUpstreamSync
        }
        saving = true
        issue = nil
        Task {
            defer { saving = false }
            do {
                let settings = try await workspace.session.api.patchSettings(input)
                let saved = Draft(settings)
                self.draft = saved
                self.original = saved
                workspace.dismissedDisk = false
                workspace.router.notify("全局设置已保存")
                await workspace.session.invalidations.invalidateNow([.resync])
            } catch {
                issue = vaultErrorMessage(error)
            }
        }
    }

    private struct Draft: Equatable {
        var numbers: [NumberField: String]
        var autoRetry: Bool
        var authorAvatar: Bool
        var audioTrack: Bool
        var interactionUpstreamSync: Bool

        init(_ settings: RuntimeSettings? = nil) {
            numbers = Dictionary(uniqueKeysWithValues: NumberField.allCases.map { field in
                (field, settings.map { field.read($0) } ?? field.recommended)
            })
            autoRetry = settings?.downloadAutoRetryEnabled ?? true
            authorAvatar = settings?.downloadAuthorAvatar ?? true
            audioTrack = settings?.downloadVideoAudioTrack ?? false
            interactionUpstreamSync = settings?.interactionUpstreamSyncEnabled ?? false
        }
    }

    private enum NumberField: CaseIterable {
        case requestDelayMinSec
        case requestDelayMaxSec
        case downloadConcurrency
        case incrementalStopThreshold
        case backfillMaxPagesPerRun
        case deepMaxPagesSafetyLimit
        case maxVideoSizeMB
        case maxOtherAssetSizeMB
        case minFreeDiskMB
        case jitterMinutes
        case maxConcurrentSyncAccounts
        case accountSyncStaggerSec
        case globalRequestDelayMinSec
        case globalRequestDelayMaxSec
        case downloadMaxAttempts
        case downloadRetryBaseDelaySec
        case downloadRetryMaxDelaySec

        private enum Value {
            case integer(KeyPath<RuntimeSettings, Int64>, WritableKeyPath<RuntimeSettingsPatch, Int64?>, ClosedRange<Int64>)
            case decimal(KeyPath<RuntimeSettings, Double>, WritableKeyPath<RuntimeSettingsPatch, Double?>, ClosedRange<Double>)
        }

        private var definition: (String, String, Value) {
            switch self {
            case .requestDelayMinSec: ("最小请求延迟（秒）", "2.5", .decimal(\.requestDelayMinSec, \.requestDelayMinSec, 1...300))
            case .requestDelayMaxSec: ("最大请求延迟（秒）", "5.5", .decimal(\.requestDelayMaxSec, \.requestDelayMaxSec, 1...300))
            case .downloadConcurrency: ("最大下载并发", "2", .integer(\.downloadConcurrency, \.downloadConcurrency, 1...4))
            case .incrementalStopThreshold: ("增量早停阈值（条）", "20", .integer(\.incrementalStopThreshold, \.incrementalStopThreshold, 1...Int64.max))
            case .backfillMaxPagesPerRun: ("单轮增量回填预算（页）", "30", .integer(\.backfillMaxPagesPerRun, \.backfillMaxPagesPerRun, 1...500))
            case .deepMaxPagesSafetyLimit: ("深度对账安全上限（页）", "2000", .integer(\.deepMaxPagesSafetyLimit, \.deepMaxPagesSafetyLimit, 1...2000))
            case .maxVideoSizeMB: ("单视频体积上限（MiB）", "2048", .integer(\.maxVideoSizeMB, \.maxVideoSizeMB, 1...Int64(Int32.max)))
            case .maxOtherAssetSizeMB: ("其他单资产体积上限（MiB）", "100", .integer(\.maxOtherAssetSizeMB, \.maxOtherAssetSizeMB, 1...Int64(Int32.max)))
            case .minFreeDiskMB: ("最低预留磁盘空间（MiB）", "1024", .integer(\.minFreeDiskMB, \.minFreeDiskMB, 64...Int64(Int32.max)))
            case .jitterMinutes: ("定时巡检抖动（分钟）", "15", .integer(\.jitterMinutes, \.jitterMinutes, 0...1440))
            case .maxConcurrentSyncAccounts: ("最大并行同步账号数", "1", .integer(\.maxConcurrentSyncAccounts, \.maxConcurrentSyncAccounts, 1...4))
            case .accountSyncStaggerSec: ("账号启动错峰（秒）", "30", .integer(\.accountSyncStaggerSec, \.accountSyncStaggerSec, 0...3600))
            case .globalRequestDelayMinSec: ("全局最小请求延迟（秒）", "2", .decimal(\.globalRequestDelayMinSec, \.globalRequestDelayMinSec, 0...300))
            case .globalRequestDelayMaxSec: ("全局最大请求延迟（秒）", "4", .decimal(\.globalRequestDelayMaxSec, \.globalRequestDelayMaxSec, 0...300))
            case .downloadMaxAttempts: ("最大下载尝试次数", "3", .integer(\.downloadMaxAttempts, \.downloadMaxAttempts, 1...10))
            case .downloadRetryBaseDelaySec: ("初始退避（秒）", "60", .integer(\.downloadRetryBaseDelaySec, \.downloadRetryBaseDelaySec, 10...86400))
            case .downloadRetryMaxDelaySec: ("最大退避（秒）", "3600", .integer(\.downloadRetryMaxDelaySec, \.downloadRetryMaxDelaySec, 10...604800))
            }
        }

        var title: String { definition.0 }
        var recommended: String { definition.1 }
        var decimal: Bool {
            if case .decimal = definition.2 { return true }
            return false
        }
        var rangeLabel: String {
            switch definition.2 {
            case .integer(_, _, let range):
                range.upperBound == Int64.max ? "≥ \(range.lowerBound)" : "\(range.lowerBound)–\(range.upperBound)"
            case .decimal(_, _, let range):
                "\(range.lowerBound.formatted())–\(range.upperBound.formatted())"
            }
        }

        static func parseDecimal(_ text: String) -> Double? {
            Double(text) ?? Double(text.replacingOccurrences(of: Locale.current.decimalSeparator ?? ".", with: "."))
        }

        func isValid(_ text: String) -> Bool {
            switch definition.2 {
            case .integer(_, _, let range): Int64(text).map(range.contains) == true
            case .decimal(_, _, let range): Self.parseDecimal(text).map(range.contains) == true
            }
        }

        func read(_ source: RuntimeSettings) -> String {
            switch definition.2 {
            case .integer(let path, _, _): String(source[keyPath: path])
            case .decimal(let path, _, _): String(source[keyPath: path])
            }
        }

        func write(_ text: String, to patch: inout RuntimeSettingsPatch) {
            switch definition.2 {
            case .integer(_, let path, _): patch[keyPath: path] = Int64(text)
            case .decimal(_, let path, _): patch[keyPath: path] = Self.parseDecimal(text)
            }
        }
    }
}

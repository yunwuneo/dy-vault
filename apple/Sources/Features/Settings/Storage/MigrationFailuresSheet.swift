import DyVaultCore
import SwiftUI

struct MigrationFailuresSheet: View {
    let migration: StorageMigrationDetailView
    let router: VaultRouter
    @State private var section = Source.migration
    @State private var page = 0
    @State private var expanded: Int?

    private enum Source: String, CaseIterable { case migration = "迁移失败", cleanup = "清理失败" }
    private let pageSize = 25
    private var rows: [StorageFailureView] { section == .migration ? migration.failures : migration.cleanupFailures }
    private var pageCount: Int { max(1, (rows.count + pageSize - 1) / pageSize) }

    var body: some View {
        StorageSheet(router: router, title: "失败明细 #\(migration.id)") {
            Picker("失败来源", selection: Binding(get: { section }, set: { next in
                setPage(0)
                section = next
            })) {
                ForEach(Source.allCases, id: \.self) { source in
                    Text(source.rawValue).tag(source)
                }
            }
            .pickerStyle(.segmented)
            if migration.summary.failuresTruncated || migration.summary.cleanupFilesFailed > migration.cleanupFailures.count {
                StorageMessage(message: "服务端仅保留了部分失败明细。", tone: .warn, icon: "exclamationmark.triangle")
            }
            if rows.isEmpty {
                Text("没有可显示的明细。").foregroundStyle(VaultColors.textSecondary)
            } else {
                Button("复制去重路径列表", systemImage: "document.on.document") {
                    var seen: Set<String> = []
                    let paths = rows.map(\.rel).filter { !$0.isEmpty && seen.insert($0).inserted }
                    copyWorkText(paths.joined(separator: "\n"))
                    router.notify("已复制 \(paths.count.formatted()) 个路径")
                }.disabled(rows.allSatisfy { $0.rel.isEmpty })
                let start = page * pageSize
                ForEach(start..<min(start + pageSize, rows.count), id: \.self) { index in
                    let row = rows[index]
                    DisclosureGroup(isExpanded: Binding(get: { expanded == index },
                                                        set: { expanded = $0 ? index : nil })) {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(StoragePresentation.error(row.code, row.message))
                            Text(Redactor.redact(row.code)).font(.caption.monospaced())
                            if !row.message.isEmpty { Text(Redactor.redact(row.message)).textSelection(.enabled) }
                        }.padding(.top, 6)
                    } label: {
                        if row.rel.isEmpty { Text("归档文件") }
                        else { StoragePathView(path: row.rel, wrap: true) }
                    }
                    .padding(VaultSpacing.sm)
                    .vaultCard(radius: VaultRadius.md)
                }
                if pageCount > 1 {
                    VaultFlowLayout(spacing: 12) {
                        Button("上一页") { setPage(page - 1) }.disabled(page == 0)
                        Text("\(page + 1) / \(pageCount)").vaultNumber(.caption)
                        Button("下一页") { setPage(page + 1) }.disabled(page + 1 >= pageCount)
                    }
                }
            }
        }
        .onAppear {
            if migration.failures.isEmpty && !migration.cleanupFailures.isEmpty { section = .cleanup }
        }
    }

    private func setPage(_ value: Int) {
        page = value
        expanded = nil
    }
}

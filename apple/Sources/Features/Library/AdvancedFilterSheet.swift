import DyVaultCore
import SwiftUI

struct AdvancedFilterSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var filter: WorksFilter
    @Binding var authorName: String?
    let session: VaultSession
    @State private var draft: WorksFilter
    @State private var draftAuthorName: String?

    init(filter: Binding<WorksFilter>, authorName: Binding<String?>, session: VaultSession) {
        _filter = filter
        _authorName = authorName
        self.session = session
        _draft = State(initialValue: filter.wrappedValue)
        _draftAuthorName = State(initialValue: authorName.wrappedValue)
    }

    private var invalidDates: Bool {
        guard let from = draft.publishedFrom, let to = draft.publishedTo else { return false }
        return Calendar.current.startOfDay(for: from) > Calendar.current.startOfDay(for: to)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Form {
                    Section("媒体") {
                        Picker("作品类型", selection: $draft.workType) {
                            Text("全部").tag(nil as WorkType?)
                            ForEach(WorkType.allCases, id: \.self) { Text($0.presentation.title).tag(Optional($0)) }
                        }
                        Picker("视频编码", selection: $draft.codec) {
                            ForEach(WorksCodecFilter.allCases, id: \.self) { Text($0.title).tag($0) }
                        }
                        NavigationLink {
                            AuthorPickerSheet(session: session, accountID: draft.accountID,
                                              includeRemoved: draft.includeRemovedRelations, selectedID: draft.authorSecUID) { author in
                                draft.authorSecUID = author?.secUID
                                draftAuthorName = author?.nickname
                            }
                        } label: {
                            LabeledContent("作者", value: draftAuthorName ?? (draft.authorSecUID == nil ? "全部作者" : "指定作者"))
                        }
                    }
                    Section("发布时间") {
                        dateRow("发布起日", date: $draft.publishedFrom)
                        dateRow("发布止日", date: $draft.publishedTo)
                        if invalidDates {
                            Text("发布止日必须在起日当天或之后。").foregroundStyle(VaultColors.warnText)
                        }
                    }
                    Section {
                        Toggle("包含源站已移除关系", isOn: $draft.includeRemovedRelations)
                    } footer: {
                        Text("关闭后仅显示当前仍在抖音列表中的作品。")
                    }
                }
                .formStyle(.grouped)
                #if os(macOS)
                HStack {
                    Button("重置", action: clearAdvanced).buttonStyle(.bordered)
                    Spacer()
                    Button("取消") { dismiss() }.buttonStyle(.bordered).keyboardShortcut(.cancelAction)
                    Button("完成", action: apply).buttonStyle(.borderedProminent).disabled(invalidDates)
                }
                .padding(12)
                .background(VaultColors.glassSurfaceSolid)
                #endif
            }
            .navigationTitle("高级筛选")
            .toolbar {
                #if os(iOS)
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("完成", action: apply).disabled(invalidDates) }
                ToolbarItem(placement: .primaryAction) { Button("清除高级筛选", action: clearAdvanced) }
                #endif
            }
        }
        #if os(macOS)
        .frame(width: 420, height: 520)
        #endif
    }

    private func dateRow(_ title: String, date: Binding<Date?>) -> some View {
        HStack {
            if date.wrappedValue != nil {
                DatePicker(title, selection: Binding(get: { date.wrappedValue ?? .now }, set: { date.wrappedValue = $0 }),
                           displayedComponents: .date)
                Button("清除\(title)", systemImage: "xmark.circle") { date.wrappedValue = nil }
                    .labelStyle(.vaultIcon).buttonStyle(.borderless)
            } else {
                Button(title, systemImage: "calendar.badge.plus") { date.wrappedValue = .now }
            }
        }
    }

    private func clearAdvanced() {
        draft.workType = nil
        draft.codec = .all
        draft.authorSecUID = nil
        draft.publishedFrom = nil
        draft.publishedTo = nil
        draft.includeRemovedRelations = true
        draftAuthorName = nil
    }

    private func apply() {
        let calendar = Calendar.current
        draft.publishedFrom = draft.publishedFrom.map { calendar.startOfDay(for: $0) }
        draft.publishedTo = draft.publishedTo.flatMap { calendar.dateInterval(of: .day, for: $0)?.end.addingTimeInterval(-0.000001) }
        filter = draft
        authorName = draftAuthorName
        dismiss()
    }
}

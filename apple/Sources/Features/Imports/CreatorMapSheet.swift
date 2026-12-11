import DyVaultCore
import SwiftUI

struct CreatorMapSheet: View {
    let workspace: VaultWorkspace
    let accountID: RecordID
    let title: String
    var suggestedName: String?
    var groupSize: Int64?
    var alreadyUnassigned = false
    @Environment(\.dismiss) private var dismiss
    @State private var method = Method.existing
    @State private var chosen: CreatorView?
    @State private var name = ""
    @State private var autoSelect = true
    @State private var saving = false
    @State private var issue: String?
    let save: (ImportCreatorOverride, Bool) async throws -> Void

    private enum Method: String, CaseIterable {
        case existing = "选择已有博主", new = "新建本地博主", automatic = "恢复自动识别", unassigned = "移到未分类"
    }

    private var action: ImportCreatorOverride? {
        let value = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return switch method {
        case .existing: chosen.map { .creator($0.id) }
        case .new: (1...256).contains(value.unicodeScalars.count) ? .createName(value) : nil
        case .automatic: .reset
        case .unassigned: .unassigned
        }
    }

    var body: some View {
        NavigationStack {
            Form {
                Picker("映射方式", selection: $method) {
                    ForEach(Method.allCases.filter { !alreadyUnassigned || $0 != .unassigned }, id: \.self) {
                        Text($0.rawValue).tag($0)
                    }
                }
                if method == .existing {
                    NavigationLink(chosen?.displayName ?? "选择已有博主") {
                        CreatorPickerSheet(workspace: workspace, accountID: accountID) { chosen = $0 }
                    }
                } else if method == .new {
                    TextField("新博主名称", text: $name)
                }
                if groupSize != nil && method != .unassigned {
                    Toggle("指定后自动勾选组内可导入作品", isOn: $autoSelect)
                }
                if let issue { Text(issue).foregroundStyle(VaultColors.dangerText) }
            }
            .formStyle(.grouped).disabled(saving)
            .navigationTitle(title)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    Button(groupSize.map { "应用到 \($0.formatted()) 件作品" } ?? "应用", action: submit)
                        .disabled(saving || action == nil || workspace.writePause != nil)
                }
            }
        }
        .onAppear { if let suggestedName { name = suggestedName; method = .new } }
        .interactiveDismissDisabled(saving)
        #if os(macOS)
        .frame(width: 460, height: 380)
        #endif
    }

    private func submit() {
        guard !saving, workspace.writePause == nil, let action else { return }
        saving = true
        Task {
            defer { saving = false }
            do {
                try await save(action, autoSelect && method != .unassigned)
                dismiss()
            } catch { issue = vaultErrorMessage(error) }
        }
    }
}

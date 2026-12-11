import DyVaultCore
import SwiftUI

struct ImportTargetDraft: Equatable {
    var mode: ImportTargetMode = .library
    var accountID: RecordID?
    var strategy: ImportCreatorStrategy = .autoDir
    var destination = ImportDefaultCreatorDraft()

    init(preset: ImportPreset? = nil, accountID: RecordID? = nil) {
        self.accountID = preset?.accountID ?? accountID
        if let preset {
            mode = preset.targetMode
            strategy = preset.strategy
            destination = .init(id: preset.creatorID, label: preset.creatorName)
        }
    }

    func isValid(accounts: [AccountView], directory: Bool, recursive: Bool) -> Bool {
        guard mode == .creator else { return true }
        guard accounts.contains(where: { $0.id == accountID && !$0.isArchived }) else { return false }
        if strategy == .singleCreator { return destination.isValid }
        return !directory || recursive
    }

    var options: ImportCreatorOptions {
        guard mode == .creator else { return .init(targetMode: .library) }
        return .init(targetMode: .creator, targetAccountID: accountID, creatorStrategy: strategy,
                     defaultCreatorID: strategy == .singleCreator ? destination.id : nil,
                     defaultCreatorName: strategy == .singleCreator ? destination.validName : nil)
    }
}

struct ImportDefaultCreatorDraft: Equatable {
    var id: RecordID?
    var label: String?
    var name = ""

    var validName: String? {
        let text = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return id == nil && !text.isEmpty ? text : nil
    }
    var isValid: Bool { id != nil || validName.map { $0.unicodeScalars.count <= 256 } == true }
}

struct ImportTargetConfigCard: View {
    let workspace: VaultWorkspace
    @Binding var draft: ImportTargetDraft
    let directory: Bool
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("导入目标").font(.headline)
            ViewThatFits(in: .horizontal) {
                HStack { targets }
                VStack(alignment: .leading) { targets }
            }
            if draft.mode == .creator {
                Picker("归属账号", selection: Binding(get: { draft.accountID }, set: chooseAccount)) {
                    Text("选择账号").tag(RecordID?.none)
                    ForEach(workspace.accounts.filter { !$0.isArchived }) { Text($0.displayName).tag(Optional($0.id)) }
                }
                if workspace.accounts.allSatisfy(\.isArchived) {
                    Button("添加账号") { workspace.router.openSettings(.newAccount) }
                }
                ImportCreatorStrategyPicker(strategy: $draft.strategy)
                if draft.strategy == .singleCreator {
                    ImportDefaultCreatorField(workspace: workspace, accountID: draft.accountID, draft: $draft.destination)
                } else if sizeClass == .compact {
                    DisclosureGroup("推荐目录结构") { directoryExample }
                } else {
                    Text("推荐目录结构").font(.subheadline.weight(.medium))
                    directoryExample
                }
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }

    private func chooseAccount(_ id: RecordID?) {
        guard id != draft.accountID else { return }
        draft.accountID = id
        draft.destination = .init()
    }

    @ViewBuilder private var targets: some View {
        target(.library, title: "普通本地导入", icon: "tray")
        target(.creator, title: "导入为博主作品", icon: "person.crop.rectangle.stack")
    }

    private func target(_ value: ImportTargetMode, title: String, icon: String) -> some View {
        Button {
            draft.mode = value
        } label: {
            Label(title, systemImage: draft.mode == value ? "checkmark.circle.fill" : icon)
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .vaultCard(radius: VaultRadius.md, fill: draft.mode == value ? VaultColors.accentSoft : VaultColors.surfaceSubtle)
        }.buttonStyle(.plain).accessibilityAddTraits(draft.mode == value ? .isSelected : [])
    }

    private var directoryExample: some View {
        Text(directory ? "/import/\n  山间散步/\n    作品.mp4\n  城市记录/\n    作品.mp4" :
                          "上传文件夹/\n  山间散步/\n    作品.mp4\n  城市记录/\n    作品.mp4")
            .font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
    }
}

struct ImportCreatorStrategyPicker: View {
    @Binding var strategy: ImportCreatorStrategy

    var body: some View {
        Picker("分类方式", selection: $strategy) {
            Text("按一级子目录识别博主").tag(ImportCreatorStrategy.autoDir)
            Text("整批归入单个博主").tag(ImportCreatorStrategy.singleCreator)
        }.pickerStyle(.menu)
    }
}

struct ImportDefaultCreatorField: View {
    let workspace: VaultWorkspace
    let accountID: RecordID?
    @Binding var draft: ImportDefaultCreatorDraft
    @State private var choosing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Button(draft.label ?? draft.id.map { "博主 #\($0)" } ?? "选择已有博主", systemImage: "person.crop.rectangle") {
                    choosing = true
                }.disabled(accountID == nil)
                if draft.id != nil {
                    Button("清除", systemImage: "xmark.circle") { draft = .init() }.labelStyle(.iconOnly)
                }
            }
            TextField("或输入新建本地博主名称", text: $draft.name)
                .textFieldStyle(.roundedBorder).disabled(draft.id != nil)
            if draft.name.unicodeScalars.count > 256 {
                Text("博主名称最多 256 个字符。").font(.caption).foregroundStyle(VaultColors.warnText)
            }
        }
        .popover(isPresented: $choosing) {
            NavigationStack {
                CreatorPickerSheet(workspace: workspace, accountID: accountID, dismissAfterPick: false) { creator in
                    draft = .init(id: creator.id, label: creator.displayName)
                    choosing = false
                }
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("关闭") { choosing = false } } }
            }
            .presentationCompactAdaptation(.sheet)
            #if os(macOS)
            .frame(width: 380, height: 430)
            #endif
        }
    }
}

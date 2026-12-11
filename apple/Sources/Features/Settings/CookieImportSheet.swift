import DyVaultCore
import SwiftUI
import UniformTypeIdentifiers

struct CookieImportSheet: View {
    let workspace: VaultWorkspace
    let accountID: RecordID
    let onDuplicate: (RecordID) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var raw = ""
    @State private var format = CookieFormat.auto
    @State private var userAgent = ""
    @State private var secUID = ""
    @State private var verifyNow = true
    @State private var choosing = false
    @State private var busy = false
    @State private var issue: String?
    @State private var debugCode: String?
    @State private var duplicate: RecordID?
    @State private var saveTask: Task<Void, Never>?

    private static let limit = 512 * 1024
    private var account: AccountView? { workspace.account(accountID) }
    private var input: CredentialsInput {
        .init(raw: raw, format: format, userAgent: userAgent.isEmpty ? nil : userAgent,
              secUID: secUID.isEmpty ? nil : secUID, verifyNow: verifyNow)
    }
    private var size: Int? {
        guard !raw.isEmpty else { return nil }
        guard raw.utf8.count <= Self.limit else { return raw.utf8.count }
        return try? APICoding.encoder().encode(input).count
    }
    private var valid: Bool {
        !raw.allSatisfy(\.isWhitespace) && (size.map { $0 <= Self.limit } ?? false) &&
            userAgent.unicodeScalars.count <= 1024 && secUID.unicodeScalars.count <= 2048 && account?.isArchived == false
    }

    var body: some View {
        NavigationStack {
            Form {
                if let account { VaultAccountBadge(account: account) }
                if account?.isArchived == true {
                    VaultNotice("请先恢复归档账号，再导入 Cookie。", tone: .warn, icon: "archivebox")
                }
                VaultNotice("Cookie 加密保存", tone: .ok, icon: "lock.fill",
                            message: "服务端使用 AES-256-GCM 加密存储。提交后清空输入，已保存的 Cookie 不会回显。")
                Section("Cookie 来源") {
                    Picker("文件格式", selection: $format) {
                        ForEach(CookieFormat.allCases, id: \.self) { Text($0.title).tag($0) }
                    }
                    Button("导入 TXT 或 JSON 文件", systemImage: "doc.badge.plus") { choosing = true }
                        #if os(macOS)
                        .dropDestination(for: URL.self) { urls, _ in
                            guard urls.count == 1, let url = urls.first, url.isFileURL else { return false }
                            read(url)
                            return true
                        }
                        #endif
                    TextEditor(text: $raw)
                        .font(.body.monospaced())
                        .frame(minHeight: 132)
                        .settingsSecretInput()
                        .accessibilityLabel("粘贴 Cookie")
                        .writingToolsBehavior(.disabled)
                    HStack {
                        Text(size.map { "\(ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .binary)) / 512 KiB" } ?? "粘贴 Cookie 或从文件导入")
                            .vaultNumber(.caption)
                            .foregroundStyle(size.map { $0 > Self.limit } == true ? VaultColors.dangerText : VaultColors.textSecondary)
                        Spacer()
                        Button("清空") { raw = "" }.disabled(raw.isEmpty)
                    }
                }
                DisclosureGroup("可选字段") {
                    TextField("User-Agent（至多 1024 字符）", text: $userAgent).settingsSecretInput()
                    TextField("sec_uid（至多 2048 字符）", text: $secUID).settingsSecretInput()
                }
                Toggle("保存后立即探测登录态", isOn: $verifyNow)
                if !verifyNow {
                    Text("保存后账号将保持暂停，直到手动验证并恢复。").font(.caption).foregroundStyle(VaultColors.textSecondary)
                }
                if let issue {
                    VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                        if let duplicate { Button("打开已有账号") { onDuplicate(duplicate) } }
                        if let debugCode { DisclosureGroup("错误代码") { Text(debugCode).font(.caption.monospaced()) } }
                    }
                }
                Button(busy ? "正在提交…" : "保存 Cookie", systemImage: "lock") { save() }
                    .buttonStyle(.borderedProminent).disabled(!valid || busy)
            }
            .formStyle(.grouped)
            .disabled(busy)
            .navigationTitle("导入 Cookie")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(busy) } }
        }
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.plainText, .json]) { result in
            switch result {
            case .success(let url): read(url)
            case .failure: issue = "无法打开选定的文件。"
            }
        }
        .interactiveDismissDisabled(busy)
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            choosing = false
            saveTask?.cancel()
            saveTask = nil
            clear()
            dismiss()
        }
        .onDisappear {
            saveTask?.cancel()
            clear()
        }
        #if os(macOS)
        .frame(minWidth: 530, minHeight: 570)
        #endif
    }

    private func read(_ url: URL) {
        guard workspace.authorized else { return }
        issue = nil
        debugCode = nil
        duplicate = nil
        guard url.isFileURL else { return }
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        do {
            let values = try url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey])
            guard values.isRegularFile == true else { issue = "请选择普通文本文件。"; return }
            guard (values.fileSize ?? 0) <= Self.limit else { issue = "文件不能超过 512 KiB。"; return }
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            let data = try handle.read(upToCount: Self.limit + 1) ?? Data()
            guard data.count <= Self.limit else { issue = "文件不能超过 512 KiB。"; return }
            guard let contents = String(data: data, encoding: .utf8) else { issue = "文件必须使用 UTF-8 编码。"; return }
            raw = contents
            if size.map({ $0 > Self.limit }) == true { issue = "编码后的请求体不能超过 512 KiB。" }
        } catch {
            issue = "无法读取文件，请检查文件权限。"
        }
    }

    private func clear() {
        raw = ""
        userAgent = ""
        secUID = ""
    }

    private func save() {
        guard !busy, valid else { return }
        let request = input
        clear()
        busy = true
        issue = nil
        debugCode = nil
        duplicate = nil
        saveTask = Task {
            defer { busy = false; saveTask = nil }
            do {
                let result = try await workspace.session.api.importCredentials(accountID, request)
                guard !Task.isCancelled, workspace.authorized else { return }
                workspace.mergeAccount(result)
                workspace.router.notify("Cookie 已保存 · \(result.authStatus.presentation.title)", tone: result.authStatus.presentation.tone)
                dismiss()
                await workspace.session.invalidations.invalidateNow([.accounts, .jobs, .downloads, .stats, .events])
            } catch {
                guard !Task.isCancelled, workspace.authorized else { return }
                duplicate = duplicateAccountID(error)
                issue = safeError(error)
            }
        }
    }

    private func safeError(_ error: any Error) -> String {
        guard case .api(let status, let code, _, let details, _) = error as? DyVaultError else {
            return "无法提交 Cookie。请检查连接后重新导入。"
        }
        if ["VALIDATION_ERROR", "CONFLICT_ACCOUNT_DUPLICATE", "ACCOUNT_ARCHIVED", "UPSTREAM_RATE_LIMITED",
            "UNAUTHORIZED", "FORBIDDEN", "NOT_FOUND"].contains(code) {
            debugCode = code
        }
        if status == 413 { return "编码后的请求体不能超过 512 KiB。" }
        if status == 422 {
            var message = "无法解析 Cookie 或可选字段。"
            if case .string(let value) = details["format"], let recognized = CookieFormat(rawValue: value) {
                message += " 格式为 \(recognized.title)。"
            }
            if case .integer(let line) = details["line_number"], line > 0 { message += " 出错位置为第 \(line) 行。" }
            return message
        }
        return ErrorMessageCatalog.message(for: code, fallback: "服务端未能保存 Cookie，请重新导入。")
    }
}

private extension CookieFormat {
    var title: String {
        switch self {
        case .auto: "自动识别"
        case .header: "Cookie Header"
        case .cookieEditorJson: "Cookie-Editor JSON"
        case .storageStateJson: "Playwright storageState JSON"
        case .netscapeTxt: "Netscape cookies.txt"
        }
    }
}

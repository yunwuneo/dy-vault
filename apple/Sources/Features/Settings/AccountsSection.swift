import DyVaultCore
import SwiftUI

struct AccountsSection: View {
    let workspace: VaultWorkspace
    @Binding var route: SettingsRoute?

    @State private var showArchived = false
    @State private var expanded: Set<RecordID> = []
    @State private var focused: RecordID?
    @State private var hasDefaultFocus = false
    @State private var focusRequest = 0
    @State private var sheet: AccountSheet?
    @State private var nextSheet: AccountSheet?
    @State private var confirmation: Confirmation?
    @State private var pending: Set<RecordID> = []
    @State private var probeAfter: [RecordID: Date] = [:]
    @State private var issue: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private enum AccountSheet: Hashable, Identifiable {
        case new, edit(RecordID), credentials(RecordID)
        var id: Self { self }
    }

    private enum Confirmation {
        case archive(AccountView), delete(AccountView)

        var account: AccountView {
            switch self { case .archive(let account), .delete(let account): account }
        }
        var title: String {
            switch self { case .archive: "停用并归档账号？"; case .delete: "彻底删除账号？" }
        }
        var action: String {
            switch self { case .archive: "停用并归档"; case .delete: "彻底删除" }
        }
        var message: String {
            switch self {
            case .archive: "归档会清除服务端保存的 Cookie 和自动重试计划，并关闭定时同步。已落盘媒体与历史快照将保留。"
            case .delete: "将永久删除账号「\(account.displayName)」。此操作无法撤销。"
            }
        }
    }

    private var current: [AccountView] { workspace.accounts.filter { !$0.isArchived } }
    private var archived: [AccountView] { workspace.accounts.filter(\.isArchived) }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: VaultSpacing.lg) {
                    GlobalBannersView(workspace: workspace)
                    HStack {
                        Text("账号管理").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                        Spacer()
                        Button("新增账号", systemImage: "plus") { sheet = .new }
                            .buttonStyle(.borderedProminent)
                    }
                    if let issue { VaultNotice(issue) }
                    if workspace.accountsLoaded && current.isEmpty && archived.isEmpty {
                        VaultEmptyState(title: "尚未添加抖音账号", icon: "person.crop.circle.badge.plus",
                                        description: "添加账号并导入 Cookie 后即可同步点赞和收藏。")
                    } else if !workspace.accountsLoaded {
                        ProgressView("正在载入账号…")
                    }
                    ForEach(current) { accountCard($0).id($0.id) }
                    Toggle("显示已归档账号（\(archived.count)）", isOn: $showArchived)
                    if showArchived {
                        ForEach(archived) { accountCard($0).id($0.id) }
                    }
                }
                .padding()
                .frame(maxWidth: 960)
                .frame(maxWidth: .infinity)
            }
            .refreshable { await reload() }
            .onChange(of: route, initial: true) { _, requested in
                if let requested { handle(requested); route = nil }
            }
            .onChange(of: workspace.accounts, initial: true) { _, accounts in
                guard !accounts.isEmpty else { return }
                if focused != nil { focusRequest += 1 }
                if let focused, workspace.account(focused)?.isArchived == true { showArchived = true }
                if !hasDefaultFocus {
                    hasDefaultFocus = true
                    if current.isEmpty { showArchived = true }
                    if focused == nil {
                        if current.count == 1, let account = current.first { expanded.insert(account.id) }
                        else if let account = workspace.accountWithWorstStatus, account.authStatus.severity > 0 { expanded.insert(account.id) }
                    }
                }
            }
            .task(id: focusRequest) {
                guard let id = focused, workspace.account(id) != nil else { return }
                await Task.yield()
                withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) { proxy.scrollTo(id, anchor: .center) }
                try? await Task.sleep(for: .seconds(2.2))
                if !Task.isCancelled, focused == id { focused = nil }
            }
        }
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            nextSheet = nil
            sheet = nil
            confirmation = nil
        }
        .sheet(item: $sheet, onDismiss: {
            if workspace.authorized, let nextSheet { sheet = nextSheet }
            nextSheet = nil
        }) { item in
            switch item {
            case .new:
                AccountFormSheet(workspace: workspace, account: nil, onSaved: completeForm, onDuplicate: openDuplicate)
            case .edit(let id):
                if let account = workspace.account(id) {
                    AccountFormSheet(workspace: workspace, account: account, onSaved: completeForm, onDuplicate: openDuplicate)
                }
            case .credentials(let id):
                CookieImportSheet(workspace: workspace, accountID: id, onDuplicate: openDuplicate)
            }
        }
        .confirmationDialog(confirmation?.title ?? "", isPresented: Binding(
            get: { confirmation != nil }, set: { if !$0 { confirmation = nil } }
        ), titleVisibility: .visible, presenting: confirmation) { action in
            Button(action.action, role: .destructive) { apply(action) }
            Button("取消", role: .cancel) {}
        } message: { action in
            Text(action.message)
        }
    }

    private func accountCard(_ account: AccountView) -> some View {
        let open = Binding(get: { expanded.contains(account.id) }, set: { value in
            if value { expanded.insert(account.id) } else { expanded.remove(account.id) }
        })
        return VStack(alignment: .leading, spacing: VaultSpacing.md) {
            DisclosureGroup(isExpanded: open) {
                diagnostics(account)
                    .padding(.top, VaultSpacing.sm)
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        VaultAccountBadge(account: account)
                        Spacer()
                        if account.isArchived { StatusBadge(.init("已归档", .neutral, "archivebox")) }
                        else { StatusBadge(account.authStatus.presentation) }
                    }
                    let stamp = account.isArchived ? account.archivedAt : account.lastHealthCheckAt
                    Text("\(account.worksCount.formatted()) 个作品 · \(account.collectionsCount.formatted()) 个收藏夹" +
                         (stamp.map { " · \($0.formatted(.relative(presentation: .named)))" } ?? ""))
                        .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
                }
            }
            TimelineView(.periodic(from: .now, by: 1)) { context in
                ViewThatFits(in: .horizontal) {
                    HStack { accountActions(account, now: context.date) }
                    VStack(alignment: .leading, spacing: 8) { accountActions(account, now: context.date) }
                }
            }
            if !account.canDelete {
                Text("此账号有关联记录，暂无法彻底删除。")
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
        }
        .padding(VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard()
        .overlay {
            if let focused, focused == account.id {
                RoundedRectangle(cornerRadius: VaultRadius.xl)
                    .strokeBorder(VaultColors.accentText, lineWidth: 2).allowsHitTesting(false)
            }
        }
    }

    @ViewBuilder private func accountActions(_ account: AccountView, now: Date) -> some View {
        if account.isArchived {
            Button("浏览历史作品", systemImage: "play.square.stack") { browse(account) }
            Button("恢复账号", systemImage: "arrow.uturn.backward") {
                run(account, message: "账号已恢复，请导入 Cookie") { try await workspace.session.api.unarchiveAccount(account.id) }
            }.disabled(pending.contains(account.id))
        } else {
            let hasCookie = account.credentialsUpdatedAt != nil
            Button(hasCookie ? "更新 Cookie" : "导入 Cookie", systemImage: "key") { sheet = .credentials(account.id) }
            Button("编辑同步策略", systemImage: "slider.horizontal.3") { sheet = .edit(account.id) }
            if hasCookie, !account.canSync {
                Button("验证并恢复", systemImage: "play.circle") {
                    run(account, message: "恢复验证已完成", probe: true) { try await workspace.session.api.resumeAccount(account.id) }
                }.disabled(pending.contains(account.id) || cooling(account, now: now))
            }
        }
        Menu("账号操作", systemImage: "ellipsis.circle") {
            if !account.isArchived {
                let wait = remainingProbe(account, now: now)
                Button(wait > 0 ? "重新探测（\(wait)s）" : "探测会话（间隔 10 秒）", systemImage: "stethoscope") {
                    run(account, message: "会话探测已完成", probe: true) { try await workspace.session.api.checkAccountSession(account.id) }
                }.disabled(account.credentialsUpdatedAt == nil || wait > 0 || cooling(account, now: now))
                if account.authStatus == .active {
                    Button("暂停", systemImage: "pause") {
                        run(account, message: "账号已暂停") { try await workspace.session.api.pauseAccount(account.id) }
                    }
                }
                Button("浏览作品", systemImage: "play.square.stack") { browse(account) }
                Button("去任务台", systemImage: "list.bullet.rectangle") {
                    workspace.chooseAccount(account.id)
                    workspace.router.openJobs(.overview)
                }
                Button("停用并归档", systemImage: "archivebox", role: .destructive) { confirmation = .archive(account) }
            }
            Button("彻底删除", systemImage: "trash", role: .destructive) { confirmation = .delete(account) }
                .disabled(!account.canDelete)
        }
        .disabled(pending.contains(account.id))
    }

    @ViewBuilder private func diagnostics(_ account: AccountView) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if account.isArchived {
                LabeledContent("归档日期", value: account.archivedAt?.formatted(date: .abbreviated, time: .shortened) ?? "—")
                    .monospacedDigit()
            } else {
                LabeledContent("抖音昵称", value: account.nickname ?? "—")
                LabeledContent("最近探测", value: account.lastHealthCheckAt?.formatted(date: .abbreviated, time: .shortened) ?? "尚未探测")
                    .monospacedDigit()
                if let until = account.cooldownUntil {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        if until > context.date {
                            VaultNotice("请求冷却至 \(until.formatted(date: .abbreviated, time: .shortened))", tone: .warn,
                                        icon: "clock", message: "请在冷却结束后探测或恢复。")
                                .monospacedDigit()
                        }
                    }
                }
                if account.authStatus == .verificationRequired {
                    VaultNotice("需要人工验证", tone: .warn, icon: "exclamationmark.shield",
                                message: "请在抖音官方页面完成人工验证，再回到这里验证并恢复。")
                }
                if let reason = account.authStatusReason,
                   reason.range(of: "invalidtag|decrypt", options: [.regularExpression, .caseInsensitive]) != nil {
                    VaultNotice("无法解密现有凭据", message: "请重新导入 Cookie 后探测登录态。")
                }
                cookieDiagnostics(account)
            }
            SyncCursorsView(cursors: account.syncCursors)
        }
        .font(.subheadline)
    }

    private func cookieDiagnostics(_ account: AccountView) -> some View {
        let keys = ["sessionid", "sessionid_ss", "ttwid", "uifid", "msToken"]
        let present = Set(account.credentialsMeta.presentKeys.map { $0.lowercased() })
        let complete = keys.filter { present.contains($0.lowercased()) }.count
        return DisclosureGroup {
            if let secUID = account.secUID {
                LabeledContent("sec_uid") {
                    Button(secUID, systemImage: "doc.on.doc") {
                        copyWorkText(secUID)
                        workspace.router.notify("已复制 sec_uid")
                    }.font(.caption.monospaced()).lineLimit(1).truncationMode(.middle)
                }
            }
            LabeledContent("凭据指纹") {
                Text(account.credentialsMeta.fingerprintSha2568 ?? "—").font(.caption.monospaced())
            }
            if let count = account.credentialsMeta.cookieCount {
                LabeledContent("Cookie 数量", value: count.formatted()).monospacedDigit()
            }
            if let updated = account.credentialsUpdatedAt {
                LabeledContent("更新时间", value: updated.formatted(.relative(presentation: .named))).monospacedDigit()
            }
            if let reason = account.authStatusReason {
                Text(Redactor.redact(reason)).font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            ForEach(keys, id: \.self) { key in
                let exists = present.contains(key.lowercased())
                LabeledContent {
                    StatusBadge(exists ? .init("已具备", .ok, "checkmark.circle") : .init("缺失", .warn, "exclamationmark.circle"))
                } label: {
                    Text(key).font(.caption.monospaced())
                }
            }
        } label: {
            Text(complete == keys.count ? "凭据诊断 · 完整 (5/5)" : "凭据诊断 · 缺 \(keys.count - complete) 项推荐键")
                .foregroundStyle(complete == keys.count ? VaultColors.okText : VaultColors.warnText)
        }
    }

    private func handle(_ route: SettingsRoute) {
        switch route {
        case .account(let id): focus(id)
        case .credentials(let id): focus(id); sheet = .credentials(id)
        case .newAccount: sheet = .new
        case .storage, .section: break
        }
    }

    private func focus(_ id: RecordID) {
        expanded.insert(id)
        focused = id
        if workspace.account(id)?.isArchived == true { showArchived = true }
        focusRequest += 1
    }

    private func completeForm(_ account: AccountView, importCookie: Bool) {
        guard workspace.authorized else { return }
        workspace.mergeAccount(account)
        focus(account.id)
        if importCookie { nextSheet = .credentials(account.id) }
        sheet = nil
    }

    private func openDuplicate(_ id: RecordID) {
        guard workspace.authorized else { return }
        sheet = nil
        focus(id)
        Task { await reload() }
    }

    private func browse(_ account: AccountView) {
        workspace.chooseAccount(account.id)
        workspace.router.openLibrary()
    }

    private func cooling(_ account: AccountView, now: Date) -> Bool { account.cooldownUntil.map { $0 > now } ?? false }

    private func remainingProbe(_ account: AccountView, now: Date) -> Int {
        let end = max(probeAfter[account.id] ?? .distantPast, account.lastHealthCheckAt?.addingTimeInterval(10) ?? .distantPast)
        return max(0, Int(ceil(end.timeIntervalSince(now))))
    }

    private func reload() async {
        do {
            let accounts = try await workspace.session.api.accounts()
            if !Task.isCancelled { workspace.replaceAccounts(accounts) }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
    }

    private func apply(_ confirmation: Confirmation) {
        let account = confirmation.account
        switch confirmation {
        case .archive:
            run(account, message: "账号已归档") { try await workspace.session.api.archiveAccount(account.id) }
        case .delete:
            guard account.canDelete else { return }
            run(account, message: "账号已删除") {
                try await workspace.session.api.deleteAccount(account.id)
                return nil
            }
        }
    }

    private func run(_ account: AccountView, message: String, probe: Bool = false,
                     operation: @escaping () async throws -> AccountView?) {
        guard pending.insert(account.id).inserted else { return }
        issue = nil
        if probe { probeAfter[account.id] = Date().addingTimeInterval(10) }
        Task {
            defer { pending.remove(account.id) }
            do {
                if let updated = try await operation() {
                    workspace.mergeAccount(updated)
                    let tone = probe ? updated.authStatus.presentation.tone : StatusTone.ok
                    workspace.router.notify(probe ? "\(message) · \(updated.authStatus.presentation.title)" : message, tone: tone)
                } else {
                    workspace.removeAccount(account.id)
                    workspace.router.notify(message)
                }
                await workspace.session.invalidations.invalidateNow([.resync])
            } catch {
                issue = accountIssue(error)
            }
        }
    }

    private func accountIssue(_ error: any Error) -> String {
        if case .api(409, "CONFLICT_JOB_RUNNING", _, _, _) = error as? DyVaultError {
            return "账号仍有排队或运行中的任务。请等待完成或到任务台取消，再归档账号。"
        }
        if case .api(409, "ACCOUNT_HAS_DATA", _, let details, _) = error as? DyVaultError,
           case .object(let references) = details["references"] {
            let titles = [
                ("work_relations", "作品关联"), ("collections", "收藏夹"), ("creators", "博主"), ("sync_cursors", "同步游标"),
                ("sync_jobs", "同步任务"), ("download_tasks", "下载任务"), ("notification_channels", "告警通道")
            ]
            let counts = titles.compactMap { key, title -> String? in
                if case .integer(let count) = references[key], count > 0 { return "\(title) \(count.formatted())" }
                return nil
            }
            if !counts.isEmpty { return "账号仍有以下关联记录，无法彻底删除。\n" + counts.joined(separator: " · ") }
        }
        return vaultErrorMessage(error)
    }
}

func duplicateAccountID(_ error: any Error) -> RecordID? {
    guard case .api(409, "CONFLICT_ACCOUNT_DUPLICATE", _, let details, _) = error as? DyVaultError else { return nil }
    if case .integer(let id) = details["existing_account_id"] { return id }
    if case .string(let id) = details["existing_account_id"] { return RecordID(id) }
    return nil
}

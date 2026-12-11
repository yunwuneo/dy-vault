import DyVaultCore
import SwiftUI

struct CreatorDetailView: View {
    let workspace: VaultWorkspace
    let creatorID: RecordID
    @Environment(\.horizontalSizeClass) private var sizeClass
    @State private var creator: CreatorView?
    @State private var issue: String?
    @State private var missing = false
    @State private var bind: CreatorBindRequest?
    private var router: VaultRouter { workspace.router }
    private var compact: Bool { sizeClass == .compact }

    private struct LoadScope: Equatable {
        let epoch: UInt64
        let authorized: Bool
    }

    var body: some View {
        Group {
            if let creator {
                LibraryView(workspace: workspace, destination: .creator(creatorID),
                            creatorHeader: .init(workspace: workspace, creator: creator, refresh: load))
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        if let issue {
                            VaultNotice(status: .init(issue, .danger, "exclamationmark.circle")) {
                                Button("重试") { Task { await load() } }
                            }.padding()
                        }
                    }
            } else if let issue {
                VaultEmptyState(title: missing ? "找不到该博主" : "无法载入博主", icon: "person.crop.circle.badge.questionmark",
                                description: issue) {
                    Button("返回博主列表") { router.navigate(.creators) }
                    if !missing { Button("重试") { Task { await load() } } }
                }
            } else {
                ProgressView("正在载入博主…")
            }
        }
        .navigationTitle(creator?.displayName ?? "博主")
        .task(id: LoadScope(epoch: workspace.session.authEpoch, authorized: workspace.authorized)) {
            guard workspace.authorized else {
                creator = nil
                issue = nil
                missing = false
                bind = nil
                return
            }
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.creators, .creator(creatorID), .accounts, .resync]) {
                await load()
            }
        }
        .onChange(of: router.creatorBindRequest, initial: true) { openBindIfRequested() }
        .sheet(item: $bind, onDismiss: router.completeSheetDismissal) { request in
            if let creator {
                BindCreatorSheet(workspace: workspace, creator: creator, initialText: request.text)
                    .overlay(alignment: compact ? .top : .bottomTrailing) { ToastOverlay(router: router) }
            }
        }
    }

    private func openBindIfRequested() {
        guard creator?.kind == .local, let request = router.creatorBindRequest, request.id == creatorID else { return }
        router.creatorBindRequest = nil
        bind = request
    }

    private func load() async {
        guard workspace.authorized, !Task.isCancelled else { return }
        let epoch = workspace.session.authEpoch
        do {
            let value = try await workspace.session.api.creator(creatorID)
            guard !Task.isCancelled, workspace.authorized, workspace.session.authEpoch == epoch,
                  router.destination == .creator(creatorID) else { return }
            if value.state == .merged, let target = value.mergedIntoCreatorID, target != creatorID {
                router.replaceWithCreator(target)
                router.notify("此博主已合并，已打开目标博主")
                return
            }
            creator = value
            issue = nil
            missing = false
            openBindIfRequested()
        } catch {
            guard !Task.isCancelled, workspace.authorized, workspace.session.authEpoch == epoch else { return }
            if case .api(404, _, _, _, _) = error as? DyVaultError {
                creator = nil
                missing = true
            }
            issue = vaultErrorMessage(error)
        }
    }
}

extension CreatorBindRequest: Identifiable {}

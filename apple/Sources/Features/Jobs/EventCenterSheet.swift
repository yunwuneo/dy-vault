import SwiftUI

struct EventCenterSheet: View {
    @Environment(\.dismiss) private var dismiss
    let workspace: VaultWorkspace

    var body: some View {
        NavigationStack {
            EventsFeedPanel(workspace: workspace, presentedAsSheet: true)
                .navigationTitle("系统事件")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("关闭") { dismiss() }
                    }
                    ToolbarItem(placement: .primaryAction) {
                        Button("在任务台查看", systemImage: "arrow.up.right.square") {
                            workspace.router.afterClosingSheet {
                                workspace.router.openEvents(unreadOnly: workspace.router.unreadEventsOnly)
                            }
                        }
                    }
                }
        }
        #if os(macOS)
        .frame(minWidth: 520, minHeight: 480)
        #endif
    }
}

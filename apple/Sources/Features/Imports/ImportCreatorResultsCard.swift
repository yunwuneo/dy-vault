import DyVaultCore
import SwiftUI

struct ImportCreatorResultsCard: View {
    let workspace: VaultWorkspace
    let creators: [ImportCommittedCreatorView]

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("已归入 \(creators.count.formatted()) 位博主").font(.headline)
            VaultFlowLayout {
                ForEach(creators) { creator in
                    Button { workspace.router.openCreator(creator.id) } label: {
                        CreatorChipView(session: workspace.session, nickname: creator.nickname, isLocal: creator.isLocal,
                                        works: creator.worksAttached)
                    }.buttonStyle(.plain)
                }
            }
            if let only = creators.first, creators.count == 1 {
                Button("打开博主", systemImage: "arrow.right") { workspace.router.openCreator(only.id) }
                    .buttonStyle(.borderedProminent)
            } else {
                Button("查看博主列表", systemImage: "arrow.right") { workspace.router.navigate(.creators) }
                    .buttonStyle(.borderedProminent)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(12).vaultCard()
    }
}

import DyVaultCore
import Foundation

struct AuthorRoute: Hashable, Identifiable {
    let secUID: String
    let nickname: String
    let uniqueID: String?
    let avatarURL: String?
    let signature: String?
    let ipLabel: String?

    var id: String { secUID }

    init(
        secUID: String,
        nickname: String,
        uniqueID: String? = nil,
        avatarURL: String? = nil,
        signature: String? = nil,
        ipLabel: String? = nil
    ) {
        self.secUID = secUID
        self.nickname = nickname
        self.uniqueID = uniqueID
        self.avatarURL = avatarURL
        self.signature = signature
        self.ipLabel = ipLabel
    }

    init?(work: WorkSummary, detail: WorkDetail? = nil) {
        guard let secUID = detail?.author.secUID ?? work.authorSecUID, !secUID.isEmpty else { return nil }
        self.init(
            secUID: secUID,
            nickname: work.displayAuthor,
            uniqueID: detail?.author.uniqueID ?? work.authorUniqueID,
            avatarURL: work.authorAvatarURL,
            signature: detail?.author.signature ?? detail?.authorSignature,
            ipLabel: detail?.ipLabel
        )
    }
}

struct PushedFeedRoute: Hashable, Identifiable {
    let id: UUID
    let seed: FeedSeed
    let contextTitle: String?
    let zoomSourcePrefix: String?

    init(
        id: UUID = UUID(),
        seed: FeedSeed,
        contextTitle: String? = nil,
        zoomSourcePrefix: String? = nil
    ) {
        self.id = id
        self.seed = seed
        self.contextTitle = contextTitle
        self.zoomSourcePrefix = zoomSourcePrefix
    }

    static func == (lhs: PushedFeedRoute, rhs: PushedFeedRoute) -> Bool {
        lhs.id == rhs.id
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(id)
    }
}

enum RootFeedSource: String, CaseIterable, Identifiable {
    case all = "全部"
    case like = "喜欢"
    case bookmark = "收藏"

    var id: Self { self }

    var workSource: WorkSourceFilter {
        switch self {
        case .all: .all
        case .like: .like
        case .bookmark: .bookmark
        }
    }
}

enum RootFeedOrder: String, CaseIterable, Identifiable {
    case random
    case latest

    var id: Self { self }

    var title: String {
        switch self {
        case .random: "随机"
        case .latest: "最新"
        }
    }

    var icon: String {
        switch self {
        case .random: "shuffle"
        case .latest: "clock"
        }
    }

    var workSort: WorkSort {
        switch self {
        case .random: .random
        case .latest: .firstSeenDesc
        }
    }
}

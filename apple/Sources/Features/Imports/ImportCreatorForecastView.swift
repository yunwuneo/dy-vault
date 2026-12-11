import DyVaultCore
import SwiftUI

struct ImportCreatorForecastView: View {
    enum Source: Equatable {
        case directory(String)
        case upload([String])
    }

    let api: APIClient
    let source: Source
    let selectSingle: () -> Void
    @State private var listing: ImportDirectoriesView?
    @State private var issue: String?

    var body: some View {
        Group {
            switch source {
            case .directory(let path):
                if let listing, listing.subpath == path {
                    let entries = listing.entries
                    forecast(title: "预计按 \(entries.count) 个一级子目录识别博主", count: entries.count,
                             lines: entries.prefix(6).map { "\($0.name) · \($0.directFileCount) 个直接文件 · \($0.directSubdirCount) 个子目录" },
                             loose: Int(clamping: listing.directFileCount), strip: false)
                } else if let issue {
                    Text(issue).font(.caption).foregroundStyle(VaultColors.warnText)
                } else {
                    ProgressView("正在读取目录预估…").controlSize(.small)
                }
            case .upload(let paths):
                if !paths.isEmpty {
                    let value = UploadForecast(paths: paths)
                    let names = value.groups.keys.sorted()
                    forecast(title: "预计识别 \(names.count) 组博主", count: names.count,
                             lines: names.prefix(6).map { "\($0) · \(value.groups[$0, default: 0]) 个文件" },
                             loose: value.looseFiles, strip: value.stripRoot)
                }
            }
        }
        .task(id: source) {
            listing = nil
            issue = nil
            guard case .directory(let path) = source else { return }
            do {
                try await Task.sleep(for: .milliseconds(250))
                let value = try await api.importDirectories(subpath: path)
                if !Task.isCancelled { listing = value }
            } catch {
                if !Task.isCancelled { issue = vaultErrorMessage(error) }
            }
        }
    }

    private func forecast(title: String, count: Int, lines: [String], loose: Int, strip: Bool) -> some View {
        let needsReview = count == 0 || loose > 0
        return VaultNotice(status: .init(title, needsReview ? .warn : .neutral, needsReview ? "exclamationmark.triangle" : "folder")) {
            ForEach(Array(lines.enumerated()), id: \.offset) { entry in Text(entry.element).font(.caption) }
            if count > 6 { Text("还有 \(count - 6) 组").font(.caption) }
            if count == 0 { Text("未识别到可用的博主子目录。").font(.caption) }
            if strip { Text("预估会忽略最外层包装目录。").font(.caption) }
            if loose > 0 { Text("\(loose) 个散落文件将在预检时尝试从元数据识别博主。").font(.caption) }
            if count > 200 { Text("子目录超过 200 个，请核对目录层级。").font(.caption).foregroundStyle(VaultColors.warnText) }
            Text("预检会读取作品元数据，分组可能随识别结果调整。").font(.caption).foregroundStyle(.secondary)
            if needsReview { Button("改为整批归入单个博主", action: selectSingle).buttonStyle(.bordered) }
        }
    }

    private struct UploadForecast {
        let stripRoot: Bool
        var groups: [String: Int] = [:]
        var looseFiles = 0

        init(paths: [String]) {
            let parts = paths.map { $0.split(separator: "/") }
            let root = parts.first?.first
            let children = Set(parts.compactMap { $0.count > 2 && Self.plausible($0[1]) ? $0[1] : nil })
            stripRoot = parts.allSatisfy { $0.count > 1 && $0.first == root }
                && (children.count > 1 || (children.count == 1 && parts.contains { $0.count == 2 }))
            for path in parts {
                let index = stripRoot ? 1 : 0
                if path.count > index + 1, Self.plausible(path[index]) {
                    groups[String(path[index]), default: 0] += 1
                } else { looseFiles += 1 }
            }
        }

        private static func plausible(_ part: Substring) -> Bool {
            part.range(of: #"^(?:[0-9]{6,}|local_[0-9a-f]{16}|\d{4}(?:-\d\d){0,2})$"#,
                       options: [.regularExpression, .caseInsensitive]) == nil
        }
    }
}

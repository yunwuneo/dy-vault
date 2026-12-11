import SwiftUI

struct StorageVolumeMeter: View {
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.accessibilityDifferentiateWithoutColor) private var differentiate
    let total: Int64?
    let used: Int64?
    let free: Int64?
    var media: Int64? = nil
    var reserve: Int64? = nil
    var compact = false

    var body: some View {
        let occupied = max(0, used ?? total.flatMap { size in free.map { size - min(size, max(0, $0)) } } ?? 0)
        let archived = min(max(0, media ?? 0), occupied)
        VStack(alignment: .leading, spacing: 6) {
            if let total, total > 0, used != nil || free != nil {
                meter(total: total, archived: archived, occupied: occupied)
            }
            VaultFlowLayout(spacing: 10) {
                if !compact, media != nil { legend("归档媒体", value: archived, icon: "film", color: VaultColors.chartVideo) }
                if !compact, used != nil || (total != nil && free != nil) {
                    legend("其他占用", value: occupied - archived, icon: "square.fill", color: VaultColors.chartOther)
                }
                legend("可用", value: free, icon: "square", color: VaultColors.textSecondary)
                if let total { Text("总计 \(VaultFormat.bytes(total))") }
                if let reserve { legend("预留", value: reserve, icon: "line.diagonal", color: VaultColors.warnText) }
            }
            .vaultNumber(compact ? .caption2 : .caption)
            .foregroundStyle(VaultColors.textSecondary)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("磁盘容量")
        .accessibilityValue("可用 \(StoragePresentation.bytes(free))，总计 \(StoragePresentation.bytes(total))"
            + (media == nil ? "" : "，归档媒体 \(VaultFormat.bytes(archived))")
            + (used == nil && (total == nil || free == nil) ? "" : "，其他占用 \(VaultFormat.bytes(occupied - archived))")
            + (reserve.map { "，预留 \(VaultFormat.bytes($0))" } ?? ""))
    }

    private func meter(total: Int64, archived: Int64, occupied: Int64) -> some View {
        GeometryReader { geometry in
            let width = geometry.size.width
            let mediaWidth = width * VaultFormat.ratio(archived, total)
            let usedWidth = width * VaultFormat.ratio(occupied, total)
            ZStack(alignment: .leading) {
                Capsule().fill(VaultColors.chartTrack)
                HStack(spacing: 0) {
                    Rectangle().fill(VaultColors.chartVideo).frame(width: mediaWidth)
                    Rectangle().fill(VaultColors.chartOther.opacity(contrast == .increased ? 0.85 : 0.55))
                        .frame(width: max(0, usedWidth - mediaWidth))
                }
                if let reserve {
                    let offset = width * (1 - VaultFormat.ratio(reserve, total))
                    Rectangle().fill(VaultColors.warnDot).frame(width: 2)
                        .offset(x: max(0, min(width - 2, offset)))
                }
            }
            .clipShape(.capsule)
            .overlay {
                if contrast == .increased { Capsule().strokeBorder(VaultColors.borderStrong) }
            }
        }
        .frame(height: compact ? 5 : 9)
        .accessibilityHidden(true)
    }

    private func legend(_ label: String, value: Int64?, icon: String, color: Color) -> some View {
        Label("\(label) \(StoragePresentation.bytes(value))", systemImage: differentiate ? icon : "circle.fill")
            .labelStyle(StorageLegendStyle(color: color))
    }
}

private struct StorageLegendStyle: LabelStyle {
    let color: Color

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon.font(.caption2).foregroundStyle(color)
            configuration.title
        }
    }
}

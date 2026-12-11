import SwiftUI

struct VaultFlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        arrange(width: proposal.width ?? .infinity, subviews: subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let layout = arrange(width: bounds.width, subviews: subviews)
        for (view, entry) in zip(subviews, layout.entries) {
            view.place(at: CGPoint(x: bounds.minX + entry.origin.x, y: bounds.minY + entry.origin.y),
                       anchor: .topLeading, proposal: ProposedViewSize(entry.size))
        }
    }

    private func arrange(width: CGFloat, subviews: Subviews) -> (size: CGSize, entries: [CGRect]) {
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0
        var maxWidth: CGFloat = 0
        var entries: [CGRect] = []
        for subview in subviews {
            let ideal = subview.sizeThatFits(.unspecified)
            let size = ideal.width <= width ? ideal : subview.sizeThatFits(.init(width: width, height: nil))
            if x > 0, x + size.width > width {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            entries.append(.init(origin: .init(x: x, y: y), size: size))
            maxWidth = max(maxWidth, x + size.width)
            rowHeight = max(rowHeight, size.height)
            x += size.width + spacing
        }
        return (.init(width: maxWidth, height: y + rowHeight), entries)
    }
}

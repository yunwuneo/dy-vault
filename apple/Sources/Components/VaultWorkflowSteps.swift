import SwiftUI

struct VaultWorkflowSteps: View {
    let titles: [String]
    let current: Int
    var finished = false
    var active = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(alignment: .top, spacing: 5) {
            ForEach(titles.indices, id: \.self) { index in
                let done = index < current || finished
                let selected = index == current && !finished
                VStack(spacing: 5) {
                    TimelineView(.animation(minimumInterval: 1 / 12, paused: reduceMotion || !active || !selected)) { context in
                        let opacity = !reduceMotion && active && selected
                            ? 0.75 + 0.25 * sin(context.date.timeIntervalSinceReferenceDate * 4) : 1
                        ZStack {
                            Circle().fill(done ? VaultColors.accentSoft : VaultColors.surfaceSubtle)
                            if done {
                                Image(systemName: "checkmark").font(.caption.weight(.bold))
                            } else {
                                Text((index + 1).formatted()).vaultNumber(.caption.weight(.semibold))
                            }
                        }
                        .foregroundStyle(done ? VaultColors.okText : selected ? VaultColors.accentText : VaultColors.textSecondary)
                        .overlay(Circle().strokeBorder(selected ? VaultColors.accent.opacity(opacity) : .clear))
                        .frame(width: 27, height: 27)
                    }
                    Text(titles[index]).font(.caption).multilineTextAlignment(.center)
                        .foregroundStyle(selected ? VaultColors.accentText : VaultColors.textSecondary)
                }
                .frame(maxWidth: .infinity)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(titles[index])
                .accessibilityValue(done ? "已完成" : selected ? "当前步骤" : "待处理")
            }
        }
    }
}

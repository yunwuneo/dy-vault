import Charts
import DyVaultCore
import SwiftUI

struct DashboardTrendCard: View {
    @State private var selectedDate: Date?
    let trend: DashboardTrend
    @Binding var days: Int
    let loading: Bool

    private struct Day: Identifiable {
        let date: Date
        let archived: Int64
        let discovered: Int64
        var id: Date { date }
    }

    private let timeZone = TimeZone.gmt

    private var points: [Day] {
        let style = Date.ISO8601FormatStyle(timeZone: timeZone).year().month().day().dateSeparator(.dash)
        return trend.points.compactMap { point in
            guard let date = try? style.parse(point.date) else { return nil }
            return Day(date: date, archived: point.archived, discovered: point.discovered)
        }
    }

    var body: some View {
        DashboardCard(title: "归档趋势") {
            Picker("日期范围", selection: $days) {
                Text("14 天").tag(14)
                Text("30 天").tag(30)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(idealWidth: 150, maxWidth: 180)
        } content: {
            let data = points
            HStack(spacing: VaultSpacing.lg) {
                legend("已归档", color: VaultColors.chartVideo, icon: "chart.line.uptrend.xyaxis")
                legend("新发现", color: VaultColors.chartDiscovered, icon: "chart.bar")
            }
            if data.contains(where: { $0.archived != 0 || $0.discovered != 0 }) {
                chart(data)
                    .frame(height: 180)
                    .opacity(loading && trend.days != days ? 0.65 : 1)
            } else {
                Text("这段时间还没有发现或归档作品。")
                    .font(.subheadline)
                    .foregroundStyle(VaultColors.textSecondary)
                    .frame(maxWidth: .infinity, minHeight: 180)
            }
        }
        .onChange(of: trend.days) { selectedDate = nil }
    }

    private func chart(_ points: [Day]) -> some View {
        let selection = selectedDate.flatMap { date in
            points.min { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) }
        }
        return Chart {
            ForEach(points) { point in
                BarMark(x: .value("日期", point.date), y: .value("新发现", point.discovered), width: .ratio(0.48))
                    .cornerRadius(3)
                    .foregroundStyle(VaultColors.chartDiscovered)
                    .accessibilityLabel("\(format(point.date)) · 新发现")
                    .accessibilityValue(point.discovered.formatted())
                AreaMark(x: .value("日期", point.date), y: .value("已归档", point.archived))
                    .interpolationMethod(.monotone)
                    .foregroundStyle(LinearGradient(colors: [VaultColors.chartVideo.opacity(0.25),
                                                             VaultColors.chartVideo.opacity(0.02)],
                                                    startPoint: .top, endPoint: .bottom))
                    .accessibilityHidden(true)
                LineMark(x: .value("日期", point.date), y: .value("已归档", point.archived))
                    .interpolationMethod(.monotone)
                    .lineStyle(.init(lineWidth: 2.3, lineCap: .round))
                    .foregroundStyle(VaultColors.chartVideo)
                    .accessibilityLabel("\(format(point.date)) · 已归档")
                    .accessibilityValue(point.archived.formatted())
            }
            if let selection {
                RuleMark(x: .value("日期", selection.date))
                    .foregroundStyle(VaultColors.borderStrong)
                    .lineStyle(.init(lineWidth: 1, dash: [3, 3]))
                    .annotation(position: .top, alignment: .center,
                                overflowResolution: .init(x: .fit(to: .chart), y: .disabled)) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(format(selection.date)).fontWeight(.semibold)
                            Text("已归档 \(selection.archived.formatted())")
                            Text("新发现 \(selection.discovered.formatted())")
                        }
                        .vaultNumber(.caption)
                        .padding(8)
                        .vaultCard(radius: VaultRadius.sm)
                        .accessibilityHidden(true)
                    }
                    .accessibilityHidden(true)
                PointMark(x: .value("日期", selection.date), y: .value("已归档", selection.archived))
                    .symbol {
                        Circle().fill(VaultColors.vaultCard)
                            .overlay(Circle().strokeBorder(VaultColors.chartVideo, lineWidth: 2))
                            .frame(width: 8, height: 8)
                    }
                    .accessibilityHidden(true)
            }
        }
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 4)) { value in
                AxisTick()
                if let date = value.as(Date.self) { AxisValueLabel { Text(format(date)).monospacedDigit() } }
            }
        }
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { value in
                AxisGridLine(stroke: .init(lineWidth: 1, dash: [3, 3])).foregroundStyle(VaultColors.borderSubtle)
                if let count = value.as(Double.self) {
                    AxisValueLabel { Text(count.formatted(.number.notation(.compactName))).monospacedDigit() }
                }
            }
        }
        .chartXSelection(value: $selectedDate)
        .chartOverlay { proxy in
            GeometryReader { geometry in
                Rectangle()
                    .fill(.clear)
                    .contentShape(Rectangle())
                    .onContinuousHover { phase in
                        switch phase {
                        case .active(let pointer):
                            if let frame = proxy.plotFrame {
                                let plot = geometry[frame]
                                selectedDate = plot.contains(pointer) ? proxy.value(atX: pointer.x - plot.minX, as: Date.self) : nil
                            }
                        case .ended: selectedDate = nil
                        }
                    }
            }
        }
        #if os(iOS)
        .sensoryFeedback(.selection, trigger: selection?.date)
        #endif
        .accessibilityLabel("归档趋势")
    }

    private func format(_ date: Date) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let parts = calendar.dateComponents([.month, .day], from: date)
        return String(format: "%02d/%02d", parts.month ?? 1, parts.day ?? 1)
    }

    private func legend(_ title: String, color: Color, icon: String) -> some View {
        Label {
            Text(title).foregroundStyle(VaultColors.textSecondary)
        } icon: {
            Image(systemName: icon).foregroundStyle(color)
        }.font(.caption)
    }
}

import SwiftUI
import Charts

struct TelemetryChart: View {
    struct Point {
        let at: Date
        let value: Double
        var segment = 0
    }

    let title: String
    let points: [Point]
    let unit: String
    let color: Color
    var bars = false
    @State private var selected: Date?
    @State private var days = 7

    private var digits: Int { unit == "В" || unit == "л" ? 1 : 0 }

    private func plot(_ values: [Point], _ last: Point) -> some View {
        let low = values.map(\.value).min() ?? 0
        let high = values.map(\.value).max() ?? 0
        let margin = max(unit == "В" ? 0.1 : 0.5, (high - low) * 0.15)
        let floor = bars ? 0 : low - margin
        let cursor = selected.flatMap { date in
            values.min { abs($0.at.timeIntervalSince(date)) < abs($1.at.timeIntervalSince(date)) }
        }
        let current = cursor ?? last
        return VStack(spacing: 12) {
            HStack {
                Note(localTime(current.at))
                Spacer()
                Text(number(current.value, digits) + " " + unit).font(.strong()).foregroundStyle(color)
            }
            Chart {
                ForEach(values.indices, id: \.self) { i in
                    let point = values[i]
                    let x = PlottableValue.value("Время", point.at)
                    let y = PlottableValue.value(unit, point.value)
                    if bars {
                        BarMark(x: x, y: y, width: .fixed(6)).cornerRadius(3).foregroundStyle(color)
                    } else {
                        LineMark(x: x, y: y, series: .value("Участок", point.segment))
                            .foregroundStyle(color).lineStyle(StrokeStyle(lineWidth: 2, lineJoin: .round))
                        PointMark(x: x, y: y).symbolSize(values.count < 50 ? 18 : 6).foregroundStyle(color)
                    }
                }
                if let cursor {
                    RuleMark(x: .value("Выбрано", cursor.at)).foregroundStyle(Color.muted)
                    PointMark(x: .value("Время", cursor.at), y: .value(unit, cursor.value))
                        .symbolSize(55).foregroundStyle(Color.ink)
                }
            }
            .chartYScale(domain: floor...(high + margin))
            .chartXAxis { AxisMarks(values: .automatic(desiredCount: 4)) }
            .chartYAxis { AxisMarks(values: .automatic(desiredCount: 4)) }
            .chartXSelection(value: $selected)
            .frame(height: 155)
            if !bars {
                HStack {
                    Note("Мин. \(number(low, digits)) \(unit)")
                    Spacer()
                    Note("Макс. \(number(high, digits)) \(unit)")
                }
            }
        }
    }

    var body: some View {
        let since = Date.now.addingTimeInterval(-Double(days) * 86400)
        let values = points.filter { $0.at >= since }
        Panel {
            Text(title).font(.strong(17))
            Picker("Период", selection: $days) {
                Text("24 часа").tag(1)
                Text("7 дней").tag(7)
                Text("30 дней").tag(30)
            }.pickerStyle(.segmented).onChange(of: days) { selected = nil }
            if let last = values.last { plot(values, last) }
            else { Note("Нет показаний за этот период") }
        }
    }
}

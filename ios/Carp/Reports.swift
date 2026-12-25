import SwiftUI
import Charts

struct Reports: View {
    let api: Client
    let name: String?
    @State private var mileage: Series?
    @State private var fuel: FuelReport?
    @State private var mileageError: String?
    @State private var fuelError: String?
    @State private var loading = false

    var body: some View {
        Screen {
            Text("Отчёты").font(.heading)
            if let name {
                Note(name)
                if let mileage {
                    Plot(title: "Пробег по месяцам", summary: period(mileage), unit: "км",
                         points: mileage.months, color: Color(0x478bff))
                } else if let mileageError { Note(mileageError, .danger) }
                if let fuel {
                    let totals = fuel.totals
                    Plot(title: "Расходы на топливо по месяцам",
                         summary: "Всего \(number(totals.cost, 2)) ₽ за \(number(totals.litres, 1)) л",
                         unit: "₽", points: fuel.costs, color: Color(0x6fd39a),
                         footnote: "В расчёт входят только заправки с указанной ценой.")
                    Plot(title: "Цена топлива", summary: fuel.change, unit: "₽/л",
                         points: fuel.trend, color: Color(0xe8b34b),
                         footnote: "Цена литра по каждой заправке за последний год.", line: true)
                } else if let fuelError { Note(fuelError, .danger) }
                if loading { ProgressView() }
                else if fuelError != nil || mileageError != nil {
                    Button("Повторить") { Task { await reload() } }.buttonStyle(ActionStyle())
                }
            } else { ConnectNotice() }
        }
        .task { await reload() }
        .refreshable { await reload() }
    }

    private func period(_ series: Series) -> String {
        guard let first = series.points.first, let last = series.points.last else { return "" }
        return "\(first.d) … \(last.d) · \(series.points.count) дн. с данными"
    }

    private func reload() async {
        guard !loading, name != nil else { return }
        loading = true
        defer { loading = false }
        do {
            mileage = try await api.send("/api/series?days=3650")
            mileageError = nil
        } catch {
            mileage = nil
            mileageError = error.localizedDescription
        }
        guard !Task.isCancelled else { return }
        do {
            fuel = try await api.send("/api/reports/fuel?days=365")
            fuelError = nil
        } catch {
            fuel = nil
            fuelError = error.localizedDescription
        }
    }
}

private struct Plot: View {
    let title: String
    let summary: String
    let unit: String
    let points: [PlotPoint]
    let color: Color
    var footnote = ""
    var line = false
    @State private var selected: Int?

    private var bounds: ClosedRange<Double> {
        let high = points.map(\.value).max() ?? 0
        let low = points.map(\.value).min() ?? 0
        let margin = max(0.5, (high - low) * 0.14)
        return (line ? low - margin : 0)...max(1, high + margin)
    }

    private var ticks: [Int] {
        Array(stride(from: 0, to: points.count, by: max(1, (points.count + 3) / 4)))
    }

    var body: some View {
        Panel {
            Text(title).font(.strong(19))
            if points.isEmpty {
                Note(unit == "км" ? "Недостаточно данных для графика" : "Заправок с ценой пока нет")
            } else {
                Note(summary)
                Chart {
                    ForEach(points.indices, id: \.self) { index in
                        let point = points[index]
                        let x = PlottableValue.value("Дата", index)
                        let y = PlottableValue.value(unit, point.value)
                        if line {
                            AreaMark(x: x, yStart: .value("Минимум", bounds.lowerBound), yEnd: y)
                                .foregroundStyle(color.opacity(0.15))
                            LineMark(x: x, y: y).foregroundStyle(color).symbol(.circle)
                                .symbolSize(24).accessibilityLabel(point.label)
                        } else {
                            let half = min(0.34, Double(points.count) * 0.10)
                            RectangleMark(xStart: .value("Начало", Double(index) - half),
                                          xEnd: .value("Конец", Double(index) + half),
                                          yStart: .value("Ноль", 0.0), yEnd: y)
                                .foregroundStyle(color).cornerRadius(4).accessibilityLabel(point.label)
                        }
                    }
                    if let selected, points.indices.contains(selected) {
                        RuleMark(x: .value("Дата", selected)).foregroundStyle(Color.ink.opacity(0.6))
                    }
                }
                .chartYScale(domain: bounds)
                .chartXScale(domain: -0.5...(Double(points.count) - 0.5))
                .chartXAxis {
                    AxisMarks(values: ticks) { value in
                        AxisValueLabel {
                            if let index = value.as(Int.self), points.indices.contains(index) {
                                let label = points[index].label
                                Text(line ? String(label.suffix(5)) : label).font(.carp(10))
                            }
                        }
                    }
                }
                .chartXSelection(value: $selected)
                .frame(height: 218)
                let index = selected.flatMap { points.indices.contains($0) ? $0 : nil } ?? points.count - 1
                let point = points[index]
                HStack {
                    Text(point.label).foregroundStyle(Color.muted)
                    Spacer()
                    Text(number(point.value, unit == "км" ? 0 : 2) + " " + unit).foregroundStyle(color)
                }.font(.strong(14))
                if !point.detail.isEmpty { Note(point.detail) }
            }
            if !footnote.isEmpty { Note(footnote) }
        }
    }
}

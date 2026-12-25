import SwiftUI

enum VehiclePanel: Identifiable {
    case fuel, battery, mileage, hours, engine, security, service(ServiceStatus)

    var id: String { title }
    var title: String {
        switch self {
        case .fuel: "Топливо"
        case .battery: "АКБ"
        case .mileage: "Пробег"
        case .hours: "Моточасы"
        case .engine: "Двигатель"
        case .security: "Охрана"
        case .service: "Обслуживание"
        }
    }
    var icon: String {
        switch self {
        case .fuel: "fuel"
        case .battery: "battery-charging"
        case .mileage: "gauge"
        case .hours: "timer"
        case .engine: "power"
        case .security: "shield"
        case .service: "wrench"
        }
    }
}

struct VehicleSheet: View {
    let panel: VehiclePanel
    let data: Dashboard
    @Environment(Store.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var history: VehicleHistory?
    @State private var series: Series?
    @State private var error: String?
    @State private var retry = 0
    @State private var onlyAuto = false
    @State private var selectedUnit: String?

    private var stale: Bool { data.freshness?.status(at: .now) == "stale" || data.collectionFailed }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Glyph(panel.icon, 22).foregroundStyle(Color.sky)
                Text(panel.title).font(.heading)
                Spacer()
                Button { dismiss() } label: {
                    Image(systemName: "xmark").font(.system(size: 14, weight: .bold))
                        .frame(width: 32, height: 32).background(Color.line, in: Circle())
                        .frame(width: 44, height: 44).contentShape(Rectangle())
                }.accessibilityLabel("Закрыть")
            }.padding(.horizontal, 18).padding(.top, 16)
            Screen {
                if case .service(let plan) = panel { service(plan) }
                else {
                    headline
                    if let error {
                        Note(error, .danger)
                        Button("Повторить") { retry += 1 }.buttonStyle(ActionStyle())
                    } else if let history {
                        details(history)
                    } else if let series {
                        mileage(series)
                    } else {
                        ProgressView("Загрузка истории…").frame(maxWidth: .infinity)
                    }
                    if case .fuel = panel { fills }
                }
            }
        }
        .task(id: "\(retry)-\(data.latest?.id ?? 0)") {
            if case .service = panel { return }
            guard let client = store.client else { return }
            error = nil
            do {
                if case .mileage = panel { series = try await client.send("/api/series?days=367") }
                else { history = try await client.send("/api/vehicle/history") }
            } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
        }
    }

    private var primary: String {
        switch panel {
        case .fuel: data.fuelText
        case .battery: data.batteryText
        case .mileage: data.mileage
        case .hours: data.hours
        case .engine: data.latest?.engineOn.map { $0 ? (stale ? "Был заведён" : "Заведён") :
                (stale ? "Был заглушен" : "Заглушен") } ?? "Нет данных"
        case .security: data.security(stale: stale)
        case .service: ""
        }
    }

    private var headline: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(primary).font(.carp(29, "ExtraBold"))
            if case .engine = panel, let temp = data.latest?.etemperature {
                Note("Температура двигателя \(number(temp)) °C")
            }
            if case .hours = panel { Note(data.source) }
            if let at = data.freshness?.lastTs {
                Note((stale ? "Последние данные · " : "Снимок · ") + localTime(at), stale ? .warn : .muted)
            }
        }
    }

    @ViewBuilder private func details(_ history: VehicleHistory) -> some View {
        switch panel {
        case .fuel:
            if let estimate = history.estimate, !stale {
                Panel(highlighted: true) {
                    Text("Запас хода ≈ \(number(Double(estimate.km))) км").font(.strong(19))
                    Note("Оценка по снижению уровня за \(estimate.distance) км · \(number(estimate.perHundred, 1)) л/100 км. Без учёта резерва.")
                }
            } else {
                Note(stale ? "Для оценки запаса хода нужен свежий снимок." :
                        "Для оценки нужны показания в литрах и отрезки с расходом топлива общей длиной от 100 км.")
            }
            sensor(history, battery: false)
        case .battery:
            sensor(history, battery: true)
        case .engine:
            Panel {
                Text("Последний запуск").font(.strong(17))
                if let run = history.sessions.first { session(run) }
                else { Note("В журнале пока нет запусков.") }
            }
            TelemetryChart(title: "Температура двигателя", points: points(history) { $0.temperature },
                           unit: "°C", color: .warn)
        case .hours:
            hours(history)
        case .security:
            Panel {
                Text("Изменения за 30 дней").font(.strong(17))
                Note("Указано время снимка, на котором замечено изменение. Между снимками возможны другие переключения.")
                if history.changes.isEmpty { Note("Изменений в снимках не обнаружено.") }
                ForEach(history.changes.indices, id: \.self) { i in
                    let change = history.changes[i]
                    Divider()
                    HStack {
                        Glyph(change.armed ? "shield-check" : "shield").foregroundStyle(change.armed ? Color.good : .muted)
                        Text(change.armed ? "Включена" : "Снята").font(.strong(14))
                        Spacer()
                        Note(localTime(change.at))
                    }
                }
            }
        case .service, .mileage: EmptyView()
        }
    }

    // Не соединяем линией разные единицы и пропуски в истории.
    private func points(_ history: VehicleHistory, value: (VehicleHistory.Sample) -> Double?) -> [TelemetryChart.Point] {
        let gap = Double(data.freshness?.intervalMinutes ?? 60) * 180
        var segment = 0
        var previous: Date?
        return history.samples.compactMap { sample in
            guard let reading = value(sample) else { segment += 1; return nil }
            if let previous, sample.at.timeIntervalSince(previous) > gap { segment += 1 }
            previous = sample.at
            return TelemetryChart.Point(at: sample.at, value: reading, segment: segment)
        }
    }

    @ViewBuilder private func sensor(_ history: VehicleHistory, battery: Bool) -> some View {
        let units = history.samples.compactMap { battery ? $0.batteryUnit : $0.fuelUnit }
        let choices = Set(units).sorted()
        let unit = selectedUnit ?? units.last ?? (battery ? "В" : "л")
        if choices.count > 1 {
            Picker("Единицы", selection: Binding(get: { unit }, set: { selectedUnit = $0 })) {
                ForEach(choices, id: \.self) { Text($0).tag($0) }
            }.pickerStyle(.segmented)
        }
        let values = points(history) { row in
            if battery { return row.batteryUnit == unit ? row.battery : nil }
            return row.fuelUnit == unit ? row.fuel : nil
        }
        let title = battery ? (unit == "В" ? "Напряжение" : "Заряд") : "Уровень топлива"
        TelemetryChart(title: title, points: values, unit: unit, color: battery ? .sky : .good)
        if battery {
            let night = history.night(unit: unit)
            Panel {
                Text("Ночью · 22:00 – 08:00").font(.strong(17))
                if let first = night.first, let last = night.last, let low = night.min(), night.count >= 2 {
                    let digits = unit == "В" ? 1 : 0
                    let delta = last - first
                    Text("\(number(first, digits)) → \(number(last, digits)) \(unit)").font(.strong(20))
                    Note("Изменение \(delta > 0 ? "+" : "")\(number(abs(delta) < 0.05 ? 0 : delta, digits)) \(unit) · минимум \(number(low, digits)) \(unit)")
                } else { Note("Для сравнения нужно два ночных замера.") }
            }
        }
    }

    private var fills: some View {
        Panel {
            Text("Последние заправки").font(.strong(17))
            if data.fuelFills.isEmpty { Note("Заправок пока нет.") }
            ForEach(data.fuelFills) { fill in
                Divider()
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("≈ \(number(fill.volumeLitres, 1)) л").font(.strong())
                        Note(localTime(fill.detectedAt))
                    }
                    Spacer()
                    Note(fill.totalCost.map { number($0, 2) + " ₽" } ?? "Без цены")
                }
            }
        }
    }

    private func mileage(_ series: Series) -> some View {
        let periods = series.mileagePeriods()
        return Group {
            Panel {
                ForEach(periods.indices, id: \.self) { i in
                    let (name, value) = periods[i]
                    HStack {
                        Note(name)
                        Spacer()
                        Text(value.map { number($0) + " км" } ?? "—").font(.strong())
                    }
                }
                Note("С начала каждого периода по UTC. Неделя начинается в понедельник.")
            }
            Plot(title: "Пробег по месяцам", summary: "Последние 12 месяцев", unit: "км",
                 points: Array(series.months.suffix(12)), color: .sky)
        }
    }

    private func session(_ run: VehicleHistory.Session) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(localTime(run.start)).font(.strong(14))
                Note(run.automatic.map { $0 ? "Автозапуск" : "Запуск" } ?? "Способ неизвестен",
                     run.automatic == true ? .good : .muted)
            }
            Spacer()
            if let seconds = run.seconds {
                Text(duration(seconds)).font(.strong(14))
            } else if run.end == nil, run.start == history?.sessions.first?.start,
                      let at = data.freshness?.lastTs, at >= run.start, !stale,
                      (data.lightsUntil ?? .distantPast) > Date.now {
                VStack(alignment: .trailing, spacing: 4) {
                    Text(duration(at.timeIntervalSince(run.start))).font(.strong(14))
                    Note("На момент снимка")
                }
            } else { Note("Нет времени остановки") }
        }
    }

    @ViewBuilder private func hours(_ history: VehicleHistory) -> some View {
        let runs = history.recentRuns.filter { !onlyAuto || $0.automatic == true }
        let finished = runs.compactMap(\.seconds)
        Toggle("Только автозапуски", isOn: $onlyAuto)
        if !finished.isEmpty {
            let bars = runs.reversed().compactMap { run in
                run.seconds.map { TelemetryChart.Point(at: run.start, value: $0 / 60) }
            }
            TelemetryChart(title: "Длительность запусков", points: bars, unit: "мин", color: .good, bars: true)
        }
        Panel {
            Text("Запуски за 30 дней").font(.strong(17))
            if runs.isEmpty { Note("За этот период запусков в журнале нет.") }
            if !finished.isEmpty { Note("Завершено \(finished.count) · \(duration(finished.reduce(0, +)))") }
            ForEach(runs.indices, id: \.self) { i in
                Divider()
                session(runs[i])
            }
        }
    }

    @ViewBuilder private func service(_ plan: ServiceStatus) -> some View {
        Text(plan.name).font(.strong(21))
        if let nearest = plan.nearest {
            Text(plan.overdue ? nearest : "Ближайший предел через " + nearest)
                .font(.strong()).foregroundStyle(plan.overdue ? Color.danger : plan.soon ? .warn : .good)
        }
        if let progress = plan.progress {
            ForEach(progress.indices, id: \.self) { i in
                let item = progress[i]
                let nearest = plan.nearest == item.label
                Panel(highlighted: nearest) {
                    HStack {
                        Text(item.title).font(.strong())
                        Spacer()
                        Note(item.interval)
                    }
                    if let fraction = item.fraction {
                        let percent = fraction >= 1 ? 100 : min(99, (fraction * 100).rounded())
                        ProgressView(value: fraction)
                            .progressViewStyle(IntervalBar(color: fraction >= 1 ? .danger : nearest ? .warn : .sky))
                            .accessibilityLabel(item.title)
                        HStack {
                            Note(fraction >= 1 ? item.label : "Осталось " + item.label)
                            Spacer()
                            Text(number(percent) + " %").font(.strong(14))
                        }
                    } else { Note(item.label, .warn) }
                }
            }
        } else { Note(plan.status) }
        Button("Открыть план ТО") { dismiss(); store.tab = .service }.buttonStyle(ActionStyle())
    }
}

private struct IntervalBar: ProgressViewStyle {
    let color: Color
    func makeBody(configuration: Configuration) -> some View {
        GeometryReader { proxy in
            Capsule().fill(Color.line)
                .overlay(alignment: .leading) {
                    Capsule().fill(color.gradient)
                        .frame(width: proxy.size.width * (configuration.fractionCompleted ?? 0))
                }
        }.frame(height: 8)
    }
}

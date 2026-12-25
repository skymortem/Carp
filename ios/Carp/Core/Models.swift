import Foundation

struct Registration: Decodable { let available: Bool }
struct Acknowledgement: Decodable {
    let ok: Bool
    let detail: String?
}
struct Telegram: Decodable {
    let botTokenSet: Bool
    let chatId: String?
}

struct Dashboard: Decodable {
    struct Snapshot: Decodable {
        let id: Int
        let isArmed, engineOn: Bool?
        let ctemperature, etemperature, outsideTemp: Double?
    }
    struct Fuel: Decodable {
        let value, unit: String
        let low: Bool
    }
    struct Battery: Decodable {
        let value: Double
        let unit: String
        let low: Bool
        var warning: String { unit == "%" ? "Низкий заряд" : "Низкое напряжение" }
    }
    struct Freshness: Decodable {
        let state: String
        let lastTs: Date?
        let intervalMinutes: Int
        func status(at now: Date) -> String {
            guard let lastTs else { return "never" }
            let minutes = floor(now.timeIntervalSince(lastTs) / 60)
            if minutes > Double(intervalMinutes) * 3 { return "stale" }
            return minutes > Double(intervalMinutes) * 1.5 ? "late" : "ok"
        }
    }
    struct Fault: Decodable {
        let code: String
        let description: String?
    }
    struct Start: Decodable {
        let active: Bool?
        let conditions: [String]
    }
    struct Fill: Decodable, Identifiable {
        let id: Int
        let detectedAt: Date
        let volumeLitres: Double
        let pricePerLitre, totalCost: Double?
        let status: String
    }
    struct Totals: Decodable {
        let count: Int
        let litres, cost: Double
    }
    let carName, deviceId, engineSource: String?
    let layout, autostartHours: String
    let latest: Snapshot?
    let currentKm, currentMh: Int?
    let fuel: Fuel?
    let battery: Battery?
    let freshness: Freshness?
    let activityAt, lightsUntil, collectFailedAt: Date?
    let runAutostart: Bool?
    var automaticRun: Bool {
        if startStatus == nil, let active = start?.active { return active }
        return runAutostart == true
    }
    let collectionFailed, obdChecked: Bool
    let obdStatus, startStatus: String?
    let obdErrors: [Fault]
    let start: Start?
    let fuelFills: [Fill]
    let fuelTotals: Totals
    let servicePlans: [ServiceStatus]

    var vehicle: Bool { layout == "vehicle" }
    var mileage: String { currentKm.map { "\(number(Double($0))) км" } ?? "—" }
    var hours: String { currentMh.map { "\(number(Double($0 / 60))) ч \($0 % 60) мин" } ?? "—" }
    var source: String {
        switch engineSource {
        case "native": "Счётчик StarLine"
        case "events": "из них автозапуск: \(autostartHours)"
        default: currentMh == nil ? "Нет данных" : "Источник неизвестен"
        }
    }
    var fuelText: String { fuel.map { "\($0.value) \($0.unit)" } ?? "—" }
    var batteryText: String { battery.map { "\(number($0.value, $0.unit == "%" ? 0 : 1)) \($0.unit)" } ?? "—" }
    func security(stale: Bool) -> String {
        guard let armed = latest?.isArmed else { return "Нет данных" }
        if stale { return armed ? "Была включена" : "Была снята" }
        return armed ? "Под охраной" : "Снята с охраны"
    }
}

struct ServiceStatus: Decodable {
    struct Progress: Decodable {
        let title, interval, label: String
        let fraction: Double?
    }
    let progress: [Progress]?
    let name, status: String
    let nearest: String?
    let overdue, soon, urgent, checkCounter: Bool
}

struct Plan: Decodable, Identifiable {
    let id: Int
    let name, lastInfo, status: String
    let notes: String?
    let intervalKm, intervalMonths, intervalMotohours: Int?
    let active, overdue, urgent, checkCounter: Bool
    var intervals: String {
        [intervalKm.map { "\($0) км" }, intervalMonths.map { "\($0) мес." },
         intervalMotohours.map { "\($0) ч" }].compactMap { $0 }.joined(separator: " · ")
    }
}

struct ServiceRecord: Decodable, Identifiable {
    let id: Int
    let planName, motohours, doneAt: String
    let mileageKm: Int?
}

struct Series: Decodable {
    struct Day: Decodable {
        let d: String
        let distanceKm: Double?
    }
    let points: [Day]
    var months: [PlotPoint] {
        var sums = [String: Double]()
        for point in points {
            if let distance = point.distanceKm {
                sums[String(point.d.prefix(7)), default: 0] += distance
            }
        }
        return sums.sorted { $0.key < $1.key }.map { PlotPoint(label: monthName($0.key), value: $0.value.rounded()) }
    }
}

struct FuelReport: Decodable {
    struct Month: Decodable {
        let m: String
        let litres, cost: Double
        let fills: Int
    }
    struct Price: Decodable {
        let d: String?
        let price: Double
    }
    struct Totals: Decodable { let cost, litres: Double }
    let months: [Month]
    let prices: [Price]
    let totals: Totals

    var costs: [PlotPoint] {
        months.map { PlotPoint(label: monthName($0.m), value: $0.cost,
                               detail: "\(number($0.litres, 1)) л · заправок \($0.fills)") }
    }
    var trend: [PlotPoint] {
        prices.map { PlotPoint(label: String(($0.d ?? "—").prefix(10)), value: $0.price) }
    }
    var change: String {
        guard let first = prices.first?.price, let last = prices.last?.price else { return "Цен пока нет" }
        let delta = first > 0 ? (last - first) / first * 100 : 0
        return "\(number(first, 2)) → \(number(last, 2)) ₽ (\(delta >= 0 ? "+" : "")\(number(delta, 1))% за год)"
    }
}

struct PlotPoint {
    let label: String
    let value: Double
    var detail: String = ""
}

func monthName(_ key: String) -> String {
    let names = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн", "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек"]
    guard let month = Int(key.suffix(2)), (1...12).contains(month) else { return key }
    return "\(names[month - 1]) \(key.prefix(4))"
}

func number(_ value: Double, _ digits: Int = 0) -> String {
    value.formatted(.number.locale(Locale(identifier: "ru_RU")).precision(.fractionLength(digits)))
}

func age(_ date: Date?, at now: Date) -> String {
    guard let date else { return "нет данных" }
    let minutes = max(0, Int(now.timeIntervalSince(date) / 60))
    if minutes == 0 { return "только что" }
    if minutes < 60 { return "\(minutes) мин назад" }
    if minutes < 1440 { return "\(minutes / 60) ч назад" }
    return "\(minutes / 1440) дн назад"
}

func utc(_ date: Date, format: String = "dd.MM.yyyy HH:mm") -> String {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = TimeZone(secondsFromGMT: 0)
    formatter.dateFormat = format
    return formatter.string(from: date)
}

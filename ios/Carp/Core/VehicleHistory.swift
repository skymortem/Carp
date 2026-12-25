import Foundation

struct VehicleHistory: Decodable {
    struct Sample: Decodable {
        let at: Date
        let temperature, fuel, battery: Double?
        let fuelUnit, batteryUnit: String?
    }

    struct Session: Decodable {
        let start: Date
        let end: Date?
        let automatic: Bool?
        var seconds: TimeInterval? {
            guard let end, end >= start else { return nil }
            return end.timeIntervalSince(start)
        }
    }

    struct Change: Decodable {
        let at: Date
        let armed: Bool
    }

    struct Estimate: Decodable {
        let km, distance: Int
        let perHundred: Double
    }

    let since: Date
    let samples: [Sample]
    let sessions: [Session]
    let changes: [Change]
    let estimate: Estimate?

    var recentRuns: [Session] { sessions.filter { $0.start >= since } }

    // Последняя ночь по часам телефона, включая ещё не закончившуюся.
    func night(unit: String, now: Date = .now, calendar: Calendar = .current) -> [Double] {
        let today = calendar.startOfDay(for: now)
        let day = calendar.date(byAdding: .day, value: calendar.component(.hour, from: now) >= 22 ? 0 : -1, to: today)!
        let start = calendar.date(bySettingHour: 22, minute: 0, second: 0, of: day)!
        let end = calendar.nextDate(after: start, matching: DateComponents(hour: 8, minute: 0), matchingPolicy: .nextTime)!
        return samples.filter { $0.at >= start && $0.at <= min(now, end) && $0.batteryUnit == unit }.compactMap(\.battery)
    }
}

extension Series {
    // Границы совпадают с дневными агрегатами /api/series.
    func mileagePeriods(at date: Date = .now) -> [(String, Double?)] {
        var calendar = Calendar(identifier: .iso8601)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        let today = utc(date, format: "yyyy-MM-dd")
        let periods: [(String, Calendar.Component)] = [
            ("Сегодня", .day), ("Неделя", .weekOfYear), ("Месяц", .month), ("Год", .year)
        ]
        return periods.map { name, component in
            let start = utc(calendar.dateInterval(of: component, for: date)!.start, format: "yyyy-MM-dd")
            let values = points.filter { $0.d >= start && $0.d <= today }.compactMap(\.distanceKm)
            return (name, values.isEmpty ? nil : values.reduce(0, +))
        }
    }
}

func localTime(_ date: Date) -> String {
    date.formatted(.dateTime.locale(Locale(identifier: "ru_RU")).day().month(.abbreviated).hour().minute())
}

func duration(_ seconds: TimeInterval) -> String {
    let minutes = Int(seconds) / 60
    if minutes == 0 { return "\(Int(seconds)) с" }
    return minutes < 60 ? "\(minutes) мин" : "\(minutes / 60) ч \(minutes % 60) мин"
}

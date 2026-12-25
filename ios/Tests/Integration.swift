import Foundation

@main
struct Integration {
    @MainActor static func main() async throws {
        let server = try Server(CommandLine.arguments[1])
        let canonical = try Server(" Carp.Example.com/ ")
        precondition(canonical.url.absoluteString == "https://carp.example.com")
        for address in ["http://example.org", "https://a:b@example.com", "https://example.com/page",
                        "https://example.com?key=x", "//other.server", "https://example.com:99999"] {
            precondition((try? Server(address)) == nil)
        }

        let api = Client(server)
        let status: Registration = try await api.send("/auth/registration")
        precondition(status.available)
        try await api.authenticate(email: "test@example.org", password: "test-only", name: "Owner")
        let empty: Dashboard = try await api.send("/api/dashboard")
        precondition(empty.carName == nil && empty.latest == nil && empty.obdStatus == "Нет данных")
        let registration: Registration = try await api.send("/auth/registration")
        precondition(!registration.available)
        let restored = Client(server, token: api.token)
        let _: Dashboard = try await restored.send("/api/dashboard")
        restored.close()
        api.close()
        let login = Client(server)
        do {
            try await login.authenticate(email: "test@example.org", password: "wrong", name: nil)
            preconditionFailure("Accepted invalid credentials")
        } catch CarpError.message { precondition(login.token == nil) }
        try await login.authenticate(email: "test@example.org", password: "test-only", name: nil)
        try await login.change("/starline/connect", body: ["login":"a", "password":"b", "app_id":"1", "app_secret":"c"])
        try await login.change("/starline/fetch")
        let _: [String: String] = try await login.send("/settings/dashboard", method: "POST", body: ["layout":"vehicle"])
        let car: Dashboard = try await login.send("/api/dashboard")
        precondition(car.vehicle && car.deviceId == "test1" && car.currentKm == 84320 && car.currentMh == 84528)
        precondition(car.fuelFills.first?.volumeLitres == 28 && car.fuelTotals.count == 0)
        precondition(car.obdStatus == nil && car.start?.conditions == ["по температуре -15 °C"])
        precondition(car.security(stale: false) == "Под охраной" && car.security(stale: true) == "Была включена")
        precondition(car.freshness?.status(at: .now.addingTimeInterval(86400)) == "stale")
        let details: VehicleHistory = try await login.send("/api/vehicle/history")
        precondition(details.samples.last?.batteryUnit == "В" && details.samples.last?.temperature == 62)
        precondition(details.recentRuns.first?.seconds == 900 && details.sessions.first?.automatic == true)
        precondition(details.changes.count == 1 && details.changes[0].armed && details.estimate == nil)
        let days: Series = try await login.send("/api/series?days=3650")
        precondition(days.months.map(\.value).reduce(0, +) == 45)
        let periods = Series(points: [.init(d: "2025-12-31", distanceKm: 20), .init(d: "2026-01-01", distanceKm: 5),
                                      .init(d: "2026-01-02", distanceKm: 12)])
        let instant = try Date.ISO8601FormatStyle().parse("2026-01-02T00:15:00Z")
        precondition(periods.mileagePeriods(at: instant).map { $0.1 } == [12, 37, 17, 17])
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        let night = VehicleHistory(since: instant.addingTimeInterval(-86400), samples: [
            .init(at: instant.addingTimeInterval(-10800), temperature: nil, fuel: nil, battery: 14, fuelUnit: nil, batteryUnit: "В"),
            .init(at: instant.addingTimeInterval(-3600), temperature: nil, fuel: nil, battery: 12.6, fuelUnit: nil, batteryUnit: "В"),
            .init(at: instant, temperature: nil, fuel: nil, battery: 83, fuelUnit: nil, batteryUnit: "%"),
            .init(at: instant, temperature: nil, fuel: nil, battery: 12.3, fuelUnit: nil, batteryUnit: "В")
        ], sessions: [], changes: [], estimate: nil)
        precondition(night.night(unit: "В", now: instant, calendar: calendar) == [12.6, 12.3])
        let report: FuelReport = try await login.send("/api/reports/fuel?days=365")
        precondition(report.costs.isEmpty && report.trend.isEmpty)
        let telegram: Telegram = try await login.send("/settings/telegram")
        precondition(!telegram.botTokenSet && telegram.chatId == nil)
        let result = try await login.diagnostic(method: "GET", endpoint: "/json/v3/device/{device_id}/data", json: "")
        precondition(result.contains("HTTP 200"))
        let denied = try await login.diagnostic(method: "POST", endpoint: "/invalid", json: "{}")
        precondition(denied.contains("HTTP 403"))

        var form = MaintenanceForm()
        form.name = "Масло"
        form.km = "0"
        precondition((try? form.operation()) == nil)
        form.km = "10000"
        form.months = "12"
        try await login.change("/service-plan/add", body: form.operation())
        let plans: [Plan] = try await login.send("/service-plan/plans")
        precondition(plans.count == 1 && plans[0].intervalMonths == 12)
        let id = plans[0].id
        var edit = MaintenanceForm(plans[0])
        edit.months = ""
        try await login.change("/service-plan/update/\(id)", method: "PUT", body: edit.operation())
        var completion = MaintenanceForm()
        completion.selected = [id]
        completion.km = "75000"
        try await login.change("/service-plan/complete", body: completion.completion())
        let updated: [Plan] = try await login.send("/service-plan/plans")
        let current: Dashboard = try await login.send("/api/dashboard")
        precondition(updated[0].intervalMonths == nil && updated[0].urgent)
        precondition(current.servicePlans.first?.nearest == "680 км")
        precondition(current.servicePlans.first?.progress?.first?.fraction == 0.932)
        try await login.change("/service-plan/delete/\(id)")
        let history: [ServiceRecord] = try await login.send("/service-plan/history")
        precondition(history.first?.planName == "Масло" && history.first?.mileageKm == 75000)
        let expired = Client(server, token: "expired")
        var called = false
        expired.onExpiry = { called = true }
        do {
            let _: Dashboard = try await expired.send("/api/dashboard")
            preconditionFailure("Accepted expired session")
        } catch CarpError.expired { precondition(called) }
        print("Swift ↔ Carp integration checks passed")
    }
}

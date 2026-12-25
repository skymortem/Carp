import Foundation

struct MaintenanceForm {
    var name = ""
    var km = ""
    var hours = ""
    var months = ""
    var notes = ""
    var selected: Set<Int> = []
    var date = Date()

    init(_ plan: Plan? = nil) {
        guard let plan else { return }
        name = plan.name
        notes = plan.notes ?? ""
        km = plan.intervalKm.map(String.init) ?? ""
        hours = plan.intervalMotohours.map(String.init) ?? ""
        months = plan.intervalMonths.map(String.init) ?? ""
    }

    private func value(_ text: String, minimum: Int, maximum: Int = Int.max) throws -> Any {
        if text.isEmpty { return NSNull() }
        guard let number = Int(text), (minimum...maximum).contains(number) else {
            throw CarpError.message("Введите целое число от \(minimum)" + (maximum < Int.max ? " до \(maximum)." : "."))
        }
        return number
    }

    func operation() throws -> [String: Any] {
        let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (1...200).contains(title.count) else { throw CarpError.message("Введите название до 200 символов.") }
        guard !km.isEmpty || !hours.isEmpty || !months.isEmpty else {
            throw CarpError.message("Укажите хотя бы один интервал ТО.")
        }
        // Explicit nulls clear previous intervals on PUT.
        return try ["name": title, "notes": notes, "interval_km": value(km, minimum: 1),
                    "interval_months": value(months, minimum: 1, maximum: 1200),
                    "interval_motohours": value(hours, minimum: 1)]
    }

    func completion() throws -> [String: Any] {
        guard !selected.isEmpty else { throw CarpError.message("Выберите операции.") }
        return try ["plan_ids": selected.sorted(), "mileage_km": value(km, minimum: 0),
                    "motohours": value(hours, minimum: 0), "date": utc(date, format: "yyyy-MM-dd")]
    }
}

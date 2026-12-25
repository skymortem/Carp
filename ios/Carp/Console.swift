import SwiftUI

private struct Query: Identifiable {
    let id: String
    let endpoint: String
    let method: String
    init(_ title: String, _ path: String, _ method: String = "GET") {
        id = title
        endpoint = "/json/" + path
        self.method = method
    }

    static let presets = [
        Query("State", "v2/device/{device_id}/state"),
        Query("Full data", "v3/device/{device_id}/data"),
        Query("Events (24h)", "v2/device/{device_id}/events", "POST"),
        Query("Position", "v1/device/{device_id}/position"),
        Query("OBD history", "v1/device/{device_id}/getObdData", "POST"),
        Query("OBD params", "device/{device_id}/obd_params"),
        Query("OBD errors", "device/{device_id}/obd_errors"),
        Query("Details", "v1/device/{device_id}/details", "POST"),
        Query("Driving score", "v2/device/{device_id}/driving_score", "POST"),
        Query("Ways (24h)", "v1/device/{device_id}/ways", "POST"),
        Query("Settings", "v4/device/{device_id}/settings"),
        Query("Event library", "v3/library/events"),
        Query("Device summary", "v2/device/{device_id}"),
    ]

    var json: String {
        let now = Int(Date().timeIntervalSince1970)
        if endpoint.hasSuffix("/ways") {
            return #"{"begin": \#(now - 86400), "end": \#(now), "split_way": true}"#
        }
        if endpoint.hasSuffix("/events") && method == "POST" {
            return #"{"period_start": \#(now - 86400), "period_end": \#(now)}"#
        }
        if endpoint.hasSuffix("/driving_score") { return #"{"day": \#(now)}"# }
        return "{}"
    }
}

struct Console: View {
    let api: Client
    let device: String?
    @Environment(\.dismiss) var dismiss
    @State private var method = "GET"
    @State private var endpoint = "/json/v3/device/{device_id}/data"
    @State private var json = "{}"
    @State private var response = ""
    @State private var busy = false

    var body: some View {
        ScrollViewReader { reader in
            Screen {
                HStack {
                    Text("Консоль StarLine API").font(.heading)
                    Spacer()
                    Button("Готово") { dismiss() }.foregroundStyle(Color.sky)
                }
                Note("Только чтение · Device ID " + (device ?? "—"))
                Panel {
                    Picker("Метод", selection: $method) {
                        Text("GET").tag("GET")
                        Text("POST").tag("POST")
                    }.pickerStyle(.segmented)
                    Field("Путь запроса", $endpoint)
                    if method == "POST" {
                        Text("Тело запроса (JSON)")
                        TextEditor(text: $json).font(.system(.footnote, design: .monospaced))
                            .frame(minHeight: 100).autocorrectionDisabled()
                            #if os(iOS)
                            .textInputAutocapitalization(.never)
                            #endif
                    }
                    Button(busy ? "Запрос…" : "Отправить") { Task { await send() } }.buttonStyle(ActionStyle())
                }.disabled(busy || device == nil)
                if !response.isEmpty {
                    Panel {
                        Text("Ответ").font(.strong(18))
                        ScrollView([.horizontal, .vertical]) {
                            Text(response).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                        }.frame(height: 300)
                    }.id("response")
                }
                Panel {
                    Text("Быстрые запросы").font(.strong(18))
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 126))]) {
                        ForEach(Query.presets) { query in
                            Button(query.id) {
                                method = query.method
                                endpoint = query.endpoint
                                json = query.json
                                Task { await send() }
                            }.buttonStyle(ActionStyle(primary: false))
                        }
                    }
                }.disabled(busy || device == nil)
            }.onChange(of: response) { _, value in
                if !value.isEmpty { reader.scrollTo("response", anchor: .top) }
            }
        }
    }

    private func send() async {
        guard !busy else { return }
        busy = true
        response = ""
        defer { busy = false }
        do { response = try await api.diagnostic(method: method, endpoint: endpoint, json: json) }
        catch { response = error.localizedDescription }
    }
}

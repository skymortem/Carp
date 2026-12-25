import SwiftUI

struct SettingsView: View {
    let api: Client
    let data: Dashboard
    @Environment(Store.self) var store
    @State private var showConsole = false
    @State private var changing = false
    @State private var layoutMessage: String?
    @State private var layoutError = false

    var body: some View {
        Screen {
            Text("Настройки").font(.heading)
            Panel {
                Text("Вид дашборда").font(.strong(20))
                HStack(spacing: 8) {
                    option("cards", "Карточки")
                    option("vehicle", "С Тигуаном")
                }.disabled(changing)
                if let layoutMessage { Note(layoutMessage, layoutError ? .danger : .good) }
                Button("Открыть дашборд →") { store.tab = .car }.foregroundStyle(Color.sky)
            }
            Text("Подключение StarLine").font(.strong(20))
            StarLineForm(api: api, data: data)
            TelegramForm(api: api)
            Panel {
                Text("Дополнительно").font(.strong(20))
                Button("Консоль StarLine API →") { showConsole = true }.foregroundStyle(Color.sky)
                Divider()
                Note(api.server.url.absoluteString)
                Button("Выйти из аккаунта") { store.logout() }.buttonStyle(ActionStyle(primary: false))
            }
        }
        .sheet(isPresented: $showConsole) {
            Console(api: api, device: data.deviceId).carpTheme()
        }
    }

    private func option(_ key: String, _ label: String) -> some View {
        let selected = data.layout == key
        return Button {
            guard !selected else { return }
            Task { await layout(key) }
        } label: {
            VStack(spacing: 8) {
                Group {
                    if key == "vehicle" {
                        CarPhoto().padding(5)
                            .background(EllipticalGradient(colors: [Color(0x1850a7).opacity(0.55), .clear]))
                    } else {
                        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 4), count: 4), spacing: 4) {
                            ForEach(0..<8, id: \.self) { i in
                                VStack(alignment: .leading, spacing: 5) {
                                    Capsule().fill(Color.sky).frame(width: 7, height: 2)
                                    Capsule().fill(Color.muted).frame(height: 2)
                                }.padding(5).frame(height: 26).background(Color(i == 0 ? 0x1d4985 : 0x21314b),
                                                                           in: .rect(cornerRadius: 4))
                            }
                        }.padding(.horizontal, 6)
                    }
                }.frame(height: 78)
                HStack(spacing: 5) {
                    Image(systemName: selected ? "checkmark.circle.fill" : "circle").foregroundStyle(Color.sky)
                    Text(label).font(.strong(12))
                }
            }.frame(maxWidth: .infinity).padding(8)
                .background(selected ? Color(0x102343) : .canvas, in: .rect(cornerRadius: 13))
                .overlay(RoundedRectangle(cornerRadius: 13).strokeBorder(selected ? Color.sky : .line, lineWidth: selected ? 2 : 1))
        }.accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func layout(_ key: String) async {
        changing = true
        defer { changing = false }
        do {
            let _: [String: String] = try await api.send("/settings/dashboard", method: "POST", body: ["layout": key])
            await store.refresh()
            layoutError = false
            layoutMessage = "Вид сохранён"
        } catch {
            layoutError = true
            layoutMessage = error.localizedDescription
        }
    }
}

private struct StarLineForm: View {
    let api: Client
    let data: Dashboard
    @Environment(Store.self) var store
    @State private var appId = ""
    @State private var secret = ""
    @State private var login = ""
    @State private var password = ""
    @State private var device = ""
    @State private var busy = false
    @State private var success = false
    @State private var error: String?

    var body: some View {
        Panel {
            if let id = data.deviceId {
                Note((data.carName ?? "StarLine") + " · Device ID " + id, .good)
            }
            Text("Приложение").font(.strong(18))
            Note("Получите ключи в разделе «Разработчикам» в личном кабинете StarLine.")
            Link("my.starline.ru ↗", destination: URL(string: "https://my.starline.ru")!).foregroundStyle(Color.sky)
            Field("App ID", $appId, "12345")
            Field("App Secret", $secret, "Секрет приложения", kind: .secret)
            Text("Аккаунт StarLine Online").font(.strong(18)).padding(.top, 8)
            Field("Логин", $login, "Почта или логин")
            Field("Пароль", $password, kind: .password)
            Field("Device ID", $device, "Необязательно")
            Note("Укажите Device ID, если автомобиль не определился автоматически. Carp сохранит данные на вашем сервере для автоматического сбора показаний.")
            Button(busy ? "Подключение…" : "Подключить StarLine") { Task { await connect() } }
                .buttonStyle(ActionStyle()).disabled([login, password, appId, secret].contains(""))
            if let error { Note(error, .danger) }
            if success {
                Note("StarLine подключён", .good)
                Text(data.mileage + " · " + data.fuelText)
                Button("К дашборду →") { store.tab = .car }.foregroundStyle(Color.sky)
            }
        }.disabled(busy)
    }

    private func connect() async {
        busy = true
        error = nil
        success = false
        defer { busy = false }
        var body = ["app_id": appId, "app_secret": secret, "login": login, "password": password]
        if !device.isEmpty { body["device_id"] = device }
        do {
            try await api.change("/starline/connect", body: body)
            secret = ""
            password = ""
            await store.refresh()
            success = true
        } catch { self.error = error.localizedDescription }
    }
}

private struct TelegramForm: View {
    let api: Client
    @State private var token = ""
    @State private var chat = ""
    @State private var status: Telegram?
    @State private var message: String?
    @State private var failed = false
    @State private var busy = false

    var body: some View {
        Panel {
            Text("Telegram-бот").font(.strong(20))
            Note("После заправки бот спросит цену за литр. Создайте бота командой /newbot, сохраните токен, напишите боту и укажите полученный Chat ID.")
            Link("@BotFather ↗", destination: URL(string: "https://t.me/BotFather")!).foregroundStyle(Color.sky)
            Field("Токен бота", $token, status?.botTokenSet == true ? "Токен сохранён" : "123456789:AA…", kind: .secret)
            Field("Chat ID владельца", $chat, status?.chatId ?? "123456789")
            HStack {
                Button("Сохранить") { Task { await update(save: true) } }.buttonStyle(ActionStyle())
                    .disabled(token.isEmpty && chat.isEmpty)
                Button("Проверить") { Task { await update(test: true) } }.buttonStyle(ActionStyle(primary: false))
            }
            if let message { Note(message, failed ? .danger : .good) }
        }.disabled(busy)
            .task { await update() }
    }

    private func update(save: Bool = false, test: Bool = false) async {
        busy = true
        failed = false
        message = nil
        defer { busy = false }
        do {
            if test {
                try await api.change("/settings/telegram/test")
                message = "Сообщение отправлено. Проверьте Telegram."
            } else if save {
                var body = [String: String]()
                if !token.isEmpty { body["bot_token"] = token }
                if !chat.isEmpty { body["chat_id"] = chat }
                let result: Telegram = try await api.send("/settings/telegram", method: "POST", body: body)
                status = result
                token = ""
                chat = ""
                failed = !result.botTokenSet || result.chatId == nil
                message = !result.botTokenSet ? "Токен не задан" : result.chatId == nil ? "Укажите Chat ID" : "Сохранено"
            } else { status = try await api.send("/settings/telegram") }
        } catch {
            failed = true
            message = error.localizedDescription
        }
    }
}

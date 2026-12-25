import SwiftUI

@main
struct CarpApp: App {
    @State private var store = Store()
    @Environment(\.scenePhase) private var phase
    @State private var started = false

    var body: some Scene {
        WindowGroup {
            ZStack {
                switch store.page {
                case .server, .login:
                    AccessView()
                case .loading:
                    VStack(spacing: 20) {
                        if let error = store.error {
                            Note(error, .danger)
                            Button("Повторить") { Task { await store.refresh() } }.buttonStyle(ActionStyle())
                            Button("Сменить сервер") { store.logout(changeServer: true) }.foregroundStyle(Color.sky)
                        } else { ProgressView("Загрузка…") }
                    }.padding(24)
                case .account:
                    if let dashboard = store.dashboard, let api = store.client {
                        Account(dashboard: dashboard, api: api)
                    }
                }
                if phase != .active {
                    Color.canvas.ignoresSafeArea()
                    Image("Brand")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .carpTheme().environment(store)
            .task {
                guard !started else { return }
                started = true
                if !store.address.isEmpty { await store.connect() }
            }
            .onChange(of: phase) { _, next in
                if next == .active && store.page == .account { Task { await store.refresh() } }
            }
        }
    }
}

struct AccessView: View {
    @Environment(Store.self) var store
    @State private var name = ""
    @State private var email = ""
    @State private var password = ""
    @State private var create = false

    var body: some View {
        @Bindable var store = store
        Screen {
            HStack(spacing: 9) {
                Image("Brand")
                Text("Carp").font(.carp(29, "ExtraBold")).tracking(-1.4)
            }.padding(.vertical, 16)
            Panel {
                if store.page == .server {
                    Text("Бортовой журнал").font(.heading)
                    Note("Укажите адрес своего сервера Carp. На нём хранятся показания автомобиля и история обслуживания.")
                    Field("Сервер Carp", $store.address, "https://carp.example.com", kind: .url)
                    Button(store.busy ? "Подключение…" : "Продолжить →") {
                        Task { await store.connect() }
                    }.buttonStyle(ActionStyle()).disabled(store.address.isEmpty)
                } else {
                    Text(create ? "Создать аккаунт" : "Вход в Carp").font(.heading)
                    Note(store.address)
                    if create {
                        Note("Вы станете владельцем этой установки. После регистрации создать второй аккаунт нельзя.")
                        Field("Имя", $name)
                    }
                    Field("Электронная почта", $email, kind: .email)
                    Field("Пароль", $password, create ? "Не менее 6 символов" : "", kind: create ? .newPassword : .password)
                    Button(store.busy ? "Подождите…" : create ? "Зарегистрироваться →" : "Войти →") {
                        Task {
                            await store.login(email: email.trimmingCharacters(in: .whitespacesAndNewlines),
                                              password: password, name: create ? name : nil)
                            password = ""
                        }
                    }.buttonStyle(ActionStyle())
                    .disabled(email.isEmpty || password.isEmpty || (create && (name.isEmpty || password.count < 6 || password.utf8.count > 72)))
                    if create && password.utf8.count > 72 { Note("Пароль превышает 72 байта в UTF-8.", .danger) }
                    if store.registration {
                        Button(create ? "Уже есть аккаунт? Войти" : "Зарегистрироваться") {
                            create.toggle()
                            store.error = nil
                        }.foregroundStyle(Color.sky)
                    }
                    Button("Сменить сервер") {
                        password = ""
                        create = false
                        store.logout(changeServer: true)
                    }.foregroundStyle(Color.muted).padding(.vertical, 6)
                }
                if let error = store.error { Note(error, .danger) }
            }
            .disabled(store.busy)
        }
    }
}

private struct Account: View {
    @Environment(Store.self) var store
    @Environment(\.accessibilityReduceMotion) var reduceMotion
    @Namespace private var tabs
    let dashboard: Dashboard
    let api: Client

    var body: some View {
        VStack(spacing: 0) {
            if let error = store.error {
                HStack {
                    Note(error, .danger)
                    Spacer()
                    Button("Повторить") { Task { await store.refresh() } }.foregroundStyle(Color.sky)
                }.padding()
            }
            Group {
                switch store.tab {
                case .car: DashboardView(data: dashboard)
                case .service: Maintenance(api: api, hasCar: dashboard.carName != nil)
                case .reports: Reports(api: api, name: dashboard.carName)
                case .settings: SettingsView(api: api, data: dashboard)
                }
            }.frame(maxWidth: .infinity, maxHeight: .infinity)
            Rectangle().fill(Color(0x293447)).frame(height: 1)
            HStack(spacing: 0) {
                ForEach(Tab.allCases, id: \.self) { tab in
                    let active = tab == store.tab
                    Button {
                        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) { store.tab = tab }
                    } label: {
                        VStack(spacing: 4) {
                            Glyph(tab.icon, 23).frame(width: 58, height: 31)
                                .background {
                                    if active {
                                        Capsule().fill(LinearGradient(colors: [Color(0x244977), Color(0x193456)],
                                                                      startPoint: .topLeading, endPoint: .bottomTrailing))
                                            .shadow(color: .sky.opacity(0.18), radius: 8)
                                            .matchedGeometryEffect(id: "tab", in: tabs)
                                    }
                                }
                            Text(tab.rawValue).font(.strong(12)).lineLimit(1).minimumScaleFactor(0.76)
                        }.foregroundStyle(active ? Color(0x7abaff) : Color(0xa8b7cc))
                            .frame(maxWidth: .infinity, minHeight: 74).contentShape(Rectangle())
                    }
                    .accessibilityAddTraits(active ? .isSelected : [])
                }
            }.background(Color(0x101722).ignoresSafeArea(edges: .bottom))
        }
        .onChange(of: store.tab) { _, tab in
            if tab == .car { Task { await store.refresh() } }
        }
    }
}

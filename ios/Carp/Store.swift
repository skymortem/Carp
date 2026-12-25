import Foundation
import Observation
import Security

enum Tab: String, CaseIterable {
    case car = "Авто", service = "ТО", reports = "Отчёты", settings = "Настройки"

    var icon: String {
        switch self {
        case .car: "gauge"
        case .service: "wrench"
        case .reports: "chart-no-axes-combined"
        case .settings: "settings-2"
        }
    }
}

private enum Keychain {
    static func query(_ server: Server) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "Carp.session",
         kSecAttrAccount as String: server.url.absoluteString]
    }

    static func read(_ server: Server) -> String? {
        var attrs = query(server)
        attrs[kSecReturnData as String] = true
        var item: CFTypeRef?
        guard SecItemCopyMatching(attrs as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func remove(_ server: Server) {
        SecItemDelete(query(server) as CFDictionary)
    }

    static func save(_ token: String, for server: Server) throws {
        remove(server)
        var attrs = query(server)
        attrs[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        attrs[kSecValueData as String] = Data(token.utf8)
        guard SecItemAdd(attrs as CFDictionary, nil) == errSecSuccess else {
            throw CarpError.message("Не удалось сохранить сессию в связке ключей.")
        }
    }
}

@MainActor @Observable
final class Store {
    enum Page { case server, login, loading, account }
    var page = Page.server
    var tab = Tab.car
    var address = UserDefaults.standard.string(forKey: "server") ?? ""
    var registration = false
    var busy = false
    var collecting = false
    private(set) var successfulCollections = 0
    var error: String?
    private(set) var client: Client?
    private(set) var dashboard: Dashboard?
    private var revision = 0

    private func makeClient(_ server: Server, token: String? = nil) -> Client {
        let api = Client(server, token: token)
        api.onExpiry = { [weak self, weak api] in
            guard let self, self.client === api else { return }
            self.logout()
            self.error = CarpError.expired.localizedDescription
        }
        return api
    }

    func connect() async {
        guard !busy else { return }
        error = nil
        busy = true
        defer { busy = false }
        do {
            let server = try Server(address)
            let api = makeClient(server, token: Keychain.read(server))
            client?.close()
            client = api
            if api.token != nil {
                page = .loading
                await refresh()
            } else {
                let status: Registration = try await api.send("/auth/registration")
                registration = status.available
                page = .login
            }
            address = server.url.absoluteString
            UserDefaults.standard.set(address, forKey: "server")
        } catch {
            self.error = error.localizedDescription
            page = .server
        }
    }

    func login(email: String, password: String, name: String?) async {
        guard let client, !busy else { return }
        busy = true
        error = nil
        defer { busy = false }
        do {
            try await client.authenticate(email: email, password: password, name: name)
            guard let token = client.token else { throw CarpError.expired }
            try Keychain.save(token, for: client.server)
            registration = false
            page = .loading
            await refresh()
        } catch {
            self.error = error.localizedDescription
        }
    }

    // The server's logout deletes the cookie. Only this client holds it.
    func logout(changeServer: Bool = false) {
        if let client {
            Keychain.remove(client.server)
            client.close()
            self.client = changeServer ? nil : makeClient(client.server)
        }
        dashboard = nil
        tab = .car
        page = changeServer ? .server : .login
        error = nil
    }

    func refresh(afterCollection: Bool = false) async {
        guard let client, client.token != nil else { return }
        revision += 1
        let version = revision
        do {
            let value: Dashboard = try await client.send("/api/dashboard")
            guard self.client === client, version == revision else { return }
            dashboard = value
            if afterCollection && !value.collectionFailed { successfulCollections += 1 }
            error = nil
            page = .account
        } catch {
            guard self.client === client, version == revision, !Task.isCancelled else { return }
            self.error = error.localizedDescription
        }
    }

    func collect() async {
        guard let client, !collecting else { return }
        guard dashboard?.deviceId != nil else {
            await refresh()
            return
        }
        collecting = true
        defer { collecting = false }
        var failure: String?
        do { try await client.change("/starline/fetch") }
        catch { failure = error.localizedDescription }
        guard self.client === client else { return }
        await refresh(afterCollection: failure == nil)
        if let failure, self.client === client { error = failure }
    }
}

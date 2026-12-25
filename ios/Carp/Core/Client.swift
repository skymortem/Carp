import Foundation

enum CarpError: LocalizedError, Equatable {
    case expired
    case message(String)

    var errorDescription: String? {
        switch self {
        case .expired: "Сессия истекла. Войдите снова."
        case let .message(text): text
        }
    }
}

struct Server: Equatable {
    let url: URL
    init(_ input: String) throws {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let error = CarpError.message("Введите адрес сервера Carp, например https://carp.example.com")
        guard !text.isEmpty, !text.contains("\\"),
              var parts = URLComponents(string: text.contains("://") ? text : "https://" + text),
              let host = parts.host?.lowercased(), !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/",
              (1...65535).contains(parts.port ?? 443) else { throw error }
        let scheme = parts.scheme?.lowercased()
        guard scheme == "https" || (scheme == "http" && ["localhost", "127.0.0.1", "[::1]"].contains(host))
        else { throw CarpError.message("Для подключения к удалённому серверу нужен HTTPS.") }
        parts.host = host
        parts.scheme = scheme
        parts.path = ""
        guard let url = parts.url else { throw error }
        self.url = url
    }
}

private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

// A session belongs to one server, including its port. Never use shared cookies or URL caches.
@MainActor
final class Client {
    let server: Server
    private let session: URLSession
    private(set) var token: String?
    var onExpiry: (() -> Void)?

    init(_ server: Server, token: String? = nil) {
        self.server = server
        self.token = token
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCache = nil
        config.timeoutIntervalForRequest = 90
        session = URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    }

    func close() {
        token = nil
        session.invalidateAndCancel()
    }

    static func decode<T: Decodable>(_ data: Data) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let raw = try decoder.singleValueContainer().decode(String.self)
            if let date = try? Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(raw) {
                return date
            }
            return try Date.ISO8601FormatStyle().parse(raw)
        }
        return try decoder.decode(T.self, from: data)
    }

    private func request(_ path: String, method: String, body: [String: Any]?) async throws -> (Data, HTTPURLResponse) {
        guard let url = URL(string: path, relativeTo: server.url)?.absoluteURL,
              url.host == server.url.host, url.scheme == server.url.scheme, url.port == server.url.port,
              url.user == nil, url.password == nil else { throw URLError(.badURL) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("access_token=" + token, forHTTPHeaderField: "Cookie") }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await session.data(for: request)
        try Task.checkCancellation()
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        if http.statusCode == 401 {
            if path == "/auth/login" { throw CarpError.message("Неверная почта или пароль.") }
            onExpiry?()
            throw CarpError.expired
        }
        if (300...399).contains(http.statusCode) {
            throw CarpError.message("Сервер перенаправляет запрос. Укажите конечный адрес Carp.")
        }
        return (data, http)
    }

    func send<T: Decodable>(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> T {
        let (data, response) = try await request(path, method: method, body: body)
        guard (200...299).contains(response.statusCode) else {
            if response.statusCode == 404 && ["/auth/registration", "/api/dashboard", "/api/vehicle/history", "/service-plan/plans"].contains(path) {
                throw CarpError.message("Проверьте адрес и обновите сервер Carp до версии с поддержкой iOS.")
            }
            let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            if response.statusCode < 500, let detail = json?["detail"] as? String {
                throw CarpError.message(detail)
            }
            throw CarpError.message(response.statusCode == 422 ? "Проверьте введённые данные." :
                "Ошибка сервера (HTTP \(response.statusCode)). Проверьте подключение и повторите попытку.")
        }
        do { return try Self.decode(data) }
        catch { throw CarpError.message("Сервер вернул неожиданные данные. Проверьте версию Carp.") }
    }

    func authenticate(email: String, password: String, name: String?) async throws {
        var body = ["email": email, "password": password]
        body["username"] = name
        let path = name == nil ? "/auth/login" : "/auth/register"
        let (data, response) = try await request(path, method: "POST", body: body)
        guard response.statusCode == 200,
              let header = response.value(forHTTPHeaderField: "Set-Cookie"),
              let cookie = HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": header], for: server.url)
                .first(where: { $0.name == "access_token" && !$0.value.isEmpty }) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"] as? String
            throw CarpError.message(detail ?? "Не удалось войти. Проверьте данные аккаунта.")
        }
        guard !cookie.isSecure || server.url.scheme == "https" else {
            throw CarpError.message("Для этой сессии нужен HTTPS.")
        }
        token = cookie.value
    }

    func change(_ path: String, method: String = "POST", body: [String: Any]? = nil) async throws {
        let result: Acknowledgement = try await send(path, method: method, body: body)
        guard result.ok else { throw CarpError.message(result.detail ?? "Не удалось сохранить изменения.") }
    }

    func diagnostic(method: String, endpoint: String, json: String) async throws -> String {
        var object: [String: Any] = [:]
        if method == "POST", !json.isEmpty {
            guard let parsed = try? JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any] else {
                throw CarpError.message("Укажите объект JSON в теле запроса.")
            }
            object = parsed
        }
        let (data, response) = try await request("/starline/api-raw", method: "POST",
            body: ["method": method, "endpoint": endpoint, "body": object])
        let result = try JSONSerialization.jsonObject(with: data, options: .fragmentsAllowed)
        let pretty = try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys, .fragmentsAllowed])
        return "HTTP \(response.statusCode)\n" + String(decoding: pretty, as: UTF8.self)
    }
}

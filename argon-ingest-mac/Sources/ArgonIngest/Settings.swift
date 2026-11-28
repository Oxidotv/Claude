import Foundation
import Security
import ArgonIngestCore

/// Ajustes de la app. El token va al Llavero de macOS; lo demás a UserDefaults.
enum AppSettings {
    private static let defaults = UserDefaults.standard
    private static let service = "tv.oxido.argon-ingest"

    static var serverURL: String {
        get { defaults.string(forKey: "serverURL") ?? "https://192.168.2.2/" }
        set { defaults.set(newValue, forKey: "serverURL") }
    }

    static var operatorEmail: String {
        get { defaults.string(forKey: "operatorEmail") ?? "" }
        set { defaults.set(newValue, forKey: "operatorEmail") }
    }

    static var allowSelfSigned: Bool {
        get { defaults.object(forKey: "allowSelfSigned") as? Bool ?? true }
        set { defaults.set(newValue, forKey: "allowSelfSigned") }
    }

    static var token: String {
        get { Keychain.read(service: service, account: "ingest-token") ?? "" }
        set { Keychain.write(newValue, service: service, account: "ingest-token") }
    }

    static func serverConfig() -> ServerConfig? {
        var text = serverURL.trimmingCharacters(in: .whitespaces)
        if !text.hasSuffix("/") { text += "/" }
        guard let url = URL(string: text), url.scheme != nil, !token.isEmpty else { return nil }
        return ServerConfig(baseURL: url, token: token, allowSelfSigned: allowSelfSigned)
    }
}

enum Keychain {
    static func read(service: String, account: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ value: String, service: String, account: String) {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return }
        var item = base
        item[kSecValueData as String] = Data(value.utf8)
        SecItemAdd(item as CFDictionary, nil)
    }
}

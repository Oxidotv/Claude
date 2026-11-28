import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public enum IngestError: LocalizedError, Equatable {
    case notConfigured
    case http(Int, String)
    case invalidResponse
    case unexpectedEndOfFile

    public var errorDescription: String? {
        switch self {
        case .notConfigured: return "Falta configurar el servidor y el token (Ajustes)."
        case let .http(status, message): return "Servidor \(status): \(message)"
        case .invalidResponse: return "Respuesta inesperada del servidor."
        case .unexpectedEndOfFile: return "El archivo terminó antes de lo esperado (¿cambió mientras se enviaba?)."
        }
    }
}

/// Conexión con Rocky. La app NUNCA habla con ArGON en Internet: solo con Rocky en la red local.
public struct ServerConfig: Equatable {
    public var baseURL: URL          // p. ej. https://192.168.2.2/
    public var token: String         // ARGON_INGEST_TOKEN de Rocky
    public var allowSelfSigned: Bool // certificado propio de la red local

    public init(baseURL: URL, token: String, allowSelfSigned: Bool) {
        self.baseURL = baseURL
        self.token = token
        self.allowSelfSigned = allowSelfSigned
    }

    public var apiURL: URL { baseURL.appendingPathComponent("ingest/api") }
    public var tusURL: URL { baseURL.appendingPathComponent("files/") }
}

/// Acepta el certificado autofirmado SOLO del servidor configurado y solo si el usuario lo permitió.
final class LocalTrustDelegate: NSObject, URLSessionDelegate {
    let host: String?
    let allowSelfSigned: Bool

    init(host: String?, allowSelfSigned: Bool) {
        self.host = host
        self.allowSelfSigned = allowSelfSigned
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        #if canImport(Security)
        if allowSelfSigned,
           challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
           challenge.protectionSpace.host == host,
           let trust = challenge.protectionSpace.serverTrust {
            completionHandler(.useCredential, URLCredential(trust: trust))
            return
        }
        #endif
        completionHandler(.performDefaultHandling, nil)
    }
}

public func makeSession(for config: ServerConfig) -> URLSession {
    let configuration = URLSessionConfiguration.default
    configuration.timeoutIntervalForRequest = 600
    configuration.timeoutIntervalForResource = 7 * 24 * 3600
    configuration.waitsForConnectivity = true
    let delegate = LocalTrustDelegate(host: config.baseURL.host, allowSelfSigned: config.allowSelfSigned)
    return URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
}

public final class APIClient {
    let config: ServerConfig
    let session: URLSession

    public init(config: ServerConfig, session: URLSession) {
        self.config = config
        self.session = session
    }

    public func projects() async throws -> [Project] {
        let response: ProjectsResponse = try await get("projects")
        return response.projects
    }

    public func manifest(projectID: String) async throws -> Manifest {
        try await get("projects/\(projectID)/manifest")
    }

    /// ¿Rocky ya tiene este contenido? Si lo encuentra sin registrar, lo registra en su casilla
    /// sin transferirlo. Así nunca se envía dos veces lo mismo.
    public func lookup(projectID: String, sha256: String, size: Int64, name: String, slot: String,
                       language: String?, operatorName: String) async throws -> LookupResult {
        let body = LookupRequest(files: [LookupRequestItem(sha256: sha256, size: size, name: name, slot: slot,
                                                           language: language)],
                                 operator_: operatorName)
        var request = URLRequest(url: config.apiURL.appendingPathComponent("projects/\(projectID)/lookup"))
        request.httpMethod = "POST"
        request.setValue("Bearer \(config.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(body)
        request.timeoutInterval = 3600 // la primera vez Rocky puede tener que calcular huellas de archivos grandes
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw IngestError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw IngestError.http(http.statusCode, errorMessage(from: data))
        }
        guard let result = try JSONDecoder().decode(LookupResponse.self, from: data).results.first else {
            throw IngestError.invalidResponse
        }
        return result
    }

    func get<T: Decodable>(_ path: String) async throws -> T {
        var request = URLRequest(url: config.apiURL.appendingPathComponent(path))
        request.setValue("Bearer \(config.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw IngestError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw IngestError.http(http.statusCode, errorMessage(from: data))
        }
        return try JSONDecoder().decode(T.self, from: data)
    }
}

func errorMessage(from data: Data) -> String {
    if let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let message = object["error"] as? String {
        return message
    }
    return String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
}

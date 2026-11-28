import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

/// Metadatos que Rocky exige en cada subida (hook pre-create de tusd).
public struct UploadMetadata: Equatable {
    public var projectID: String
    public var slot: String
    public var filename: String
    public var sha256: String
    public var operatorName: String
    public var language: String?
    public var versionID: String?

    public init(projectID: String, slot: String, filename: String, sha256: String,
                operatorName: String, language: String? = nil, versionID: String? = nil) {
        self.projectID = projectID
        self.slot = slot
        self.filename = filename
        self.sha256 = sha256
        self.operatorName = operatorName
        self.language = language
        self.versionID = versionID
    }

    /// Cabecera Upload-Metadata del protocolo tus: "clave base64(valor),clave base64(valor)".
    public var header: String {
        var pairs: [(String, String)] = [
            ("project_id", projectID), ("slot", slot), ("filename", filename),
            ("sha256", sha256), ("operator", operatorName),
        ]
        if let language, !language.isEmpty { pairs.append(("language", language)) }
        if let versionID, !versionID.isEmpty { pairs.append(("version_id", versionID)) }
        return pairs.map { "\($0.0) \(Data($0.1.utf8).base64EncodedString())" }.joined(separator: ",")
    }

    /// Identifica la subida para poder reanudarla tras un corte o tras cerrar la app.
    public var resumeKey: String { "\(projectID)|\(slot)|\(sha256)" }
}

/// Guarda la URL de cada subida en curso para reanudarla.
public protocol UploadURLStore: AnyObject {
    func url(for key: String) -> URL?
    func set(_ url: URL, for key: String)
    func remove(_ key: String)
}

public final class UserDefaultsUploadStore: UploadURLStore {
    let defaults: UserDefaults
    let prefix = "tus.upload."

    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    public func url(for key: String) -> URL? { defaults.string(forKey: prefix + key).flatMap(URL.init(string:)) }
    public func set(_ url: URL, for key: String) { defaults.set(url.absoluteString, forKey: prefix + key) }
    public func remove(_ key: String) { defaults.removeObject(forKey: prefix + key) }
}

/// Cliente del protocolo tus 1.0 (creación + PATCH por trozos + reanudación con HEAD).
public final class TusUploader {
    public static let chunkSize = 64 * 1024 * 1024

    let config: ServerConfig
    let session: URLSession
    let store: UploadURLStore
    let chunkSize: Int

    public init(config: ServerConfig, session: URLSession, store: UploadURLStore, chunkSize: Int = TusUploader.chunkSize) {
        self.config = config
        self.session = session
        self.store = store
        self.chunkSize = chunkSize
    }

    /// Envía el archivo completo; si había una subida previa del mismo contenido, continúa desde donde quedó.
    public func upload(file: URL, size: Int64, metadata: UploadMetadata,
                       progress: @escaping (Int64) -> Void) async throws {
        let key = metadata.resumeKey
        var uploadURL: URL?
        var offset: Int64 = 0

        if let previous = store.url(for: key), let remoteOffset = try await currentOffset(of: previous) {
            uploadURL = previous
            offset = remoteOffset
        } else {
            store.remove(key)
        }
        if uploadURL == nil {
            let created = try await create(size: size, metadata: metadata)
            store.set(created, for: key)
            uploadURL = created
            offset = 0
        }
        guard let target = uploadURL else { throw IngestError.invalidResponse }
        progress(offset)

        let handle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        while offset < size {
            try Task.checkCancellation()
            try handle.seek(toOffset: UInt64(offset))
            guard let data = try handle.read(upToCount: chunkSize), !data.isEmpty else {
                throw IngestError.unexpectedEndOfFile
            }
            offset = try await patch(target, offset: offset, data: data)
            progress(offset)
        }
        store.remove(key)
    }

    func baseRequest(_ url: URL, method: String) -> URLRequest {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("1.0.0", forHTTPHeaderField: "Tus-Resumable")
        request.setValue("Bearer \(config.token)", forHTTPHeaderField: "Authorization")
        return request
    }

    func create(size: Int64, metadata: UploadMetadata) async throws -> URL {
        var request = baseRequest(config.tusURL, method: "POST")
        request.setValue(String(size), forHTTPHeaderField: "Upload-Length")
        request.setValue(metadata.header, forHTTPHeaderField: "Upload-Metadata")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw IngestError.invalidResponse }
        guard http.statusCode == 201, let location = http.value(forHTTPHeaderField: "Location"),
              let url = URL(string: location, relativeTo: config.tusURL)?.absoluteURL else {
            throw IngestError.http(http.statusCode, errorMessage(from: data))
        }
        return url
    }

    /// Offset ya recibido por el servidor, o nil si la subida ya no existe (caducó o se borró).
    func currentOffset(of url: URL) async throws -> Int64? {
        let request = baseRequest(url, method: "HEAD")
        let (_, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw IngestError.invalidResponse }
        if http.statusCode == 404 || http.statusCode == 410 || http.statusCode == 403 { return nil }
        guard http.statusCode == 200, let value = http.value(forHTTPHeaderField: "Upload-Offset"),
              let offset = Int64(value) else { return nil }
        return offset
    }

    func patch(_ url: URL, offset: Int64, data: Data) async throws -> Int64 {
        var request = baseRequest(url, method: "PATCH")
        request.setValue(String(offset), forHTTPHeaderField: "Upload-Offset")
        request.setValue("application/offset+octet-stream", forHTTPHeaderField: "Content-Type")
        let (body, response) = try await session.upload(for: request, from: data)
        guard let http = response as? HTTPURLResponse else { throw IngestError.invalidResponse }
        guard http.statusCode == 204, let value = http.value(forHTTPHeaderField: "Upload-Offset"),
              let newOffset = Int64(value) else {
            throw IngestError.http(http.statusCode, errorMessage(from: body))
        }
        return newOffset
    }
}

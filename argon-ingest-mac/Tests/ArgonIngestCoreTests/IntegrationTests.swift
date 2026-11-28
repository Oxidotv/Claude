import XCTest
@testable import ArgonIngestCore

/// Prueba de extremo a extremo contra un Rocky real o de pruebas (argon-ingest + tusd).
/// Solo corre si se definen las variables:
///   ARGON_E2E_URL=http://127.0.0.1:8088/   ARGON_E2E_TOKEN=...   ARGON_E2E_PROJECT=<project_id>
/// En `swift test` normal se salta.
final class IntegrationTests: XCTestCase {
    var config: ServerConfig!
    var project: String!

    override func setUpWithError() throws {
        let env = ProcessInfo.processInfo.environment
        guard let raw = env["ARGON_E2E_URL"], let url = URL(string: raw),
              let token = env["ARGON_E2E_TOKEN"], let project = env["ARGON_E2E_PROJECT"] else {
            throw XCTSkip("ARGON_E2E_URL / ARGON_E2E_TOKEN / ARGON_E2E_PROJECT no definidas")
        }
        config = ServerConfig(baseURL: url, token: token, allowSelfSigned: true)
        self.project = project
    }

    final class MemoryStore: UploadURLStore {
        var urls: [String: URL] = [:]
        func url(for key: String) -> URL? { urls[key] }
        func set(_ url: URL, for key: String) { urls[key] = url }
        func remove(_ key: String) { urls[key] = nil }
    }

    func makeFile(_ name: String, bytes: Int) throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString)-\(name)")
        var data = Data(count: bytes)
        for index in 0..<bytes { data[index] = UInt8(truncatingIfNeeded: index &* 31 &+ 7) }
        try data.write(to: url)
        return url
    }

    func testProjectsManifestAndChunkedUpload() async throws {
        let session = makeSession(for: config)
        let api = APIClient(config: config, session: session)
        let projects = try await api.projects()
        XCTAssertTrue(projects.contains { $0.id == project })

        let file = try makeFile("35 DIAS_DIALOGOS.wav", bytes: 300_000)
        let sha = try FileHasher.sha256(of: file)
        let uploader = TusUploader(config: config, session: session, store: MemoryStore(), chunkSize: 64 * 1024)
        var reports: [Int64] = []
        try await uploader.upload(file: file, size: 300_000,
                                  metadata: UploadMetadata(projectID: project, slot: "sound_dialogue",
                                                           filename: file.lastPathComponent, sha256: sha,
                                                           operatorName: "e2e@oxido.tv")) { reports.append($0) }
        XCTAssertEqual(reports.last, 300_000)
        XCTAssertGreaterThan(reports.count, 4) // varios PATCH de 64 KB

        try await Task.sleep(nanoseconds: 500_000_000)
        let manifest = try await api.manifest(projectID: project)
        XCTAssertTrue(manifest.alreadyReceived(slotID: "sound_dialogue", sha256: sha))
    }

    func testResumeAfterInterruption() async throws {
        let session = makeSession(for: config)
        let store = MemoryStore()
        let uploader = TusUploader(config: config, session: session, store: store, chunkSize: 50_000)
        let file = try makeFile("MIPELI-THEATRICAL-esMX-SUB.srt", bytes: 200_000)
        let sha = try FileHasher.sha256(of: file)
        let meta = UploadMetadata(projectID: project, slot: "subs", filename: "MIPELI-THEATRICAL-esMX-SUB.srt",
                                  sha256: sha, operatorName: "e2e@oxido.tv", language: "es-MX")

        // Simula un corte: se crea la subida y se envía solo el primer trozo.
        let target = try await uploader.create(size: 200_000, metadata: meta)
        store.set(target, for: meta.resumeKey)
        let handle = try FileHandle(forReadingFrom: file)
        let first = try handle.read(upToCount: 50_000)!
        try handle.close()
        let afterFirst = try await uploader.patch(target, offset: 0, data: first)
        XCTAssertEqual(afterFirst, 50_000)

        // La siguiente llamada debe reanudar desde 50 000 (HEAD), no empezar de cero.
        var firstReported: Int64?
        try await uploader.upload(file: file, size: 200_000, metadata: meta) { sent in
            if firstReported == nil { firstReported = sent }
        }
        XCTAssertEqual(firstReported, 50_000)
        XCTAssertNil(store.url(for: meta.resumeKey))

        try await Task.sleep(nanoseconds: 500_000_000)
        let manifest = try await APIClient(config: config, session: session).manifest(projectID: project)
        let subs = manifest.slots.first { $0.id == "subs" }?.receivedFiles ?? []
        XCTAssertTrue(subs.contains { $0.sha256 == sha && $0.language == "es-MX" })
    }

    /// Lo que ya está en Rocky no se vuelve a enviar: ni lo registrado, ni lo que está en disco sin registrar.
    /// Requiere ARGON_E2E_PROJECT_DIR = carpeta del proyecto en el servidor de pruebas.
    func testLookupFindsWhatIsAlreadyOnRocky() async throws {
        guard let projectDir = ProcessInfo.processInfo.environment["ARGON_E2E_PROJECT_DIR"] else {
            throw XCTSkip("ARGON_E2E_PROJECT_DIR no definida")
        }
        let session = makeSession(for: config)
        let api = APIClient(config: config, session: session)

        // 1) Un archivo que nunca se subió: no está.
        let fresh = try makeFile("nuevo-stem.wav", bytes: 12_345)
        let freshSha = try FileHasher.sha256(of: fresh)
        let absent = try await api.lookup(projectID: project, sha256: freshSha, size: 12_345, name: "nuevo-stem.wav",
                                          slot: "sound_stems", language: nil, operatorName: "e2e")
        XCTAssertEqual(absent.status, "absent")

        // 2) Un QuickTime copiado a mano en otra carpeta del proyecto: se registra sin enviarlo.
        let legacyFolder = URL(fileURLWithPath: projectDir).appendingPathComponent("viejo")
        try FileManager.default.createDirectory(at: legacyFolder, withIntermediateDirectories: true)
        let legacy = legacyFolder.appendingPathComponent("35D_PROXY_TC.mov")
        try FileManager.default.copyItem(at: try makeFile("proxy.mov", bytes: 77_777), to: legacy)
        let legacySha = try FileHasher.sha256(of: legacy)
        let adopted = try await api.lookup(projectID: project, sha256: legacySha, size: 77_777, name: "35D_PROXY_TC.mov",
                                           slot: "picture_proxy", language: nil, operatorName: "e2e")
        XCTAssertEqual(adopted.status, "adopted")
        XCTAssertEqual(adopted.rel_path, "01-PICTURE/PROXY/35D-PROXY-TC.mov")
        XCTAssertTrue(FileManager.default.fileExists(atPath: legacy.path)) // el original sigue en su sitio

        // 3) La segunda vez ya está registrado.
        let registered = try await api.lookup(projectID: project, sha256: legacySha, size: 77_777, name: "copia.mov",
                                              slot: "picture_proxy", language: nil, operatorName: "e2e")
        XCTAssertEqual(registered.status, "registered")
    }

    func testWrongTokenIsRejected() async throws {
        let bad = ServerConfig(baseURL: config.baseURL, token: "wrong", allowSelfSigned: true)
        let session = makeSession(for: bad)
        do {
            _ = try await APIClient(config: bad, session: session).projects()
            XCTFail("Debería rechazar el token")
        } catch let IngestError.http(status, _) {
            XCTAssertEqual(status, 401)
        }
        let file = try makeFile("x.wav", bytes: 10)
        let uploader = TusUploader(config: bad, session: session, store: MemoryStore())
        do {
            try await uploader.upload(file: file, size: 10,
                                      metadata: UploadMetadata(projectID: project, slot: "sound_dialogue",
                                                               filename: "x.wav", sha256: try FileHasher.sha256(of: file),
                                                               operatorName: "e2e")) { _ in }
            XCTFail("Debería rechazar la subida")
        } catch let IngestError.http(status, _) {
            XCTAssertEqual(status, 401)
        }
    }
}

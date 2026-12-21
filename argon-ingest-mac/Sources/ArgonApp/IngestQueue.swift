import AppKit
import Foundation
import UserNotifications
import ArgonIngestCore

/// One file waiting to go to Rocky. Saved between launches until it is sent.
struct IngestItem: Identifiable, Equatable, Codable {
    enum State: Equatable, Codable {
        case ready
        case hashing(Double)
        case checking
        case uploading(Double)
        case done
        case alreadyOnRocky(String)
        case failed(String)

        var isFinal: Bool {
            switch self {
            case .done, .alreadyOnRocky: return true
            default: return false
            }
        }
    }

    var id = UUID()
    let path: String
    let size: Int64
    let projectID: String
    let projectTitle: String
    var slotID: String?
    var language: String
    var state: State = .ready
    var sha256: String?

    var url: URL { URL(fileURLWithPath: path) }
    var name: String { url.lastPathComponent }
}

/// Trusts Rocky's own certificate, only for Rocky (same rule as the ArGON window).
final class RockySessionDelegate: NSObject, URLSessionDelegate {
    let host: String?
    init(host: String?) { self.host = host }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        if space.authenticationMethod == NSURLAuthenticationMethodServerTrust, space.host == host,
           let trust = space.serverTrust, RockyTrust.evaluate(trust, host: space.host) {
            completionHandler(.useCredential, URLCredential(trust: trust))
            return
        }
        completionHandler(.performDefaultHandling, nil)
    }
}

/// The app's upload queue. It lives as long as the app: closing the Ingest window does not stop
/// it, the Dock shows how many files are left, and unsent files come back after a restart
/// (tus resumes each one from where it stopped).
@MainActor
final class IngestQueue: ObservableObject {
    @Published var project: (id: String, title: String)?
    @Published private(set) var manifests: [String: Manifest] = [:]
    @Published var items: [IngestItem] = [] { didSet { persist() } }
    @Published var isSending = false
    @Published var message: String?

    /// The signed-in ArGON session, read from the ArGON window when needed.
    var sessionToken: () async -> String? = { nil }

    private var sendTask: Task<Void, Never>?
    private static let storeKey = "ingest.queue.v1"

    init() {
        if let data = UserDefaults.standard.data(forKey: Self.storeKey),
           let saved = try? JSONDecoder().decode([IngestItem].self, from: data) {
            // Interrupted transfers go back to "ready"; tus resumes them from the last byte Rocky has.
            items = saved.filter { !$0.state.isFinal && FileManager.default.fileExists(atPath: $0.path) }
                .map { var item = $0; if case .failed = item.state {} else { item.state = .ready }; return item }
        }
    }

    var pendingCount: Int { items.filter { !$0.state.isFinal }.count }
    func slots(for projectID: String) -> [Slot] { manifests[projectID]?.slots ?? [] }

    func open(projectID: String, title: String) {
        project = (projectID, title)
        Task { await loadManifest(projectID) }
    }

    // MARK: - Rocky

    private func clients() async throws -> (APIClient, TusUploader) {
        guard let token = await sessionToken(), !token.isEmpty else {
            throw IngestError.http(401, "Sign in to ArGON in the main window first.")
        }
        let config = ServerConfig(baseURL: ArgonServer.url, token: token, allowSelfSigned: false)
        let configuration = URLSessionConfiguration.default
        configuration.timeoutIntervalForRequest = 600
        configuration.timeoutIntervalForResource = 7 * 24 * 3600
        configuration.waitsForConnectivity = true
        let session = URLSession(configuration: configuration, delegate: RockySessionDelegate(host: ArgonServer.url.host),
                                 delegateQueue: nil)
        return (APIClient(config: config, session: session),
                TusUploader(config: config, session: session, store: UserDefaultsUploadStore()))
    }

    func loadManifest(_ projectID: String) async {
        do {
            let (api, _) = try await clients()
            manifests[projectID] = try await api.manifest(projectID: projectID)
            suggestMissingSlots(projectID)
            message = nil
        } catch {
            message = error.localizedDescription
        }
    }

    // MARK: - Queue

    func add(urls: [URL]) {
        guard let project else { return }
        let available = Set(slots(for: project.id).map(\.id))
        for url in urls {
            for file in expand(url) where !items.contains(where: { $0.path == file.path && $0.projectID == project.id }) {
                let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0
                let suggestion = SlotSuggester.suggest(fileName: file.lastPathComponent,
                                                       parentFolders: relativeParents(of: file, under: url),
                                                       availableSlots: available)
                items.append(IngestItem(path: file.path, size: size, projectID: project.id, projectTitle: project.title,
                                        slotID: suggestion.slot, language: suggestion.language ?? ""))
            }
        }
        updateBadge()
    }

    private func suggestMissingSlots(_ projectID: String) {
        let available = Set(slots(for: projectID).map(\.id))
        for index in items.indices where items[index].projectID == projectID && items[index].slotID == nil {
            let suggestion = SlotSuggester.suggest(fileName: items[index].name, availableSlots: available)
            items[index].slotID = suggestion.slot
            if items[index].language.isEmpty { items[index].language = suggestion.language ?? "" }
        }
    }

    /// Folders are walked recursively; hidden files and packages are skipped.
    private func expand(_ url: URL) -> [URL] {
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory) else { return [] }
        guard isDirectory.boolValue else { return url.lastPathComponent.hasPrefix(".") ? [] : [url] }
        let enumerator = FileManager.default.enumerator(at: url, includingPropertiesForKeys: [.isRegularFileKey],
                                                        options: [.skipsHiddenFiles, .skipsPackageDescendants])
        var files: [URL] = []
        while let next = enumerator?.nextObject() as? URL {
            if (try? next.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true { files.append(next) }
        }
        return files.sorted { $0.path < $1.path }
    }

    private func relativeParents(of file: URL, under root: URL) -> [String] {
        let rootPath = root.standardizedFileURL.path
        let parent = file.deletingLastPathComponent().standardizedFileURL.path
        guard parent.hasPrefix(rootPath) else { return [] }
        let base = root.hasDirectoryPath || parent != rootPath ? [root.lastPathComponent] : []
        return base + parent.dropFirst(rootPath.count).split(separator: "/").map(String.init)
    }

    func remove(_ ids: Set<IngestItem.ID>) {
        items.removeAll { ids.contains($0.id) && !isActive($0) }
        updateBadge()
    }

    func clearFinished() {
        items.removeAll { $0.state.isFinal }
        updateBadge()
    }

    private func isActive(_ item: IngestItem) -> Bool {
        switch item.state {
        case .hashing, .checking, .uploading: return isSending
        default: return false
        }
    }

    func update(_ id: IngestItem.ID, _ change: (inout IngestItem) -> Void) {
        guard let index = items.firstIndex(where: { $0.id == id }) else { return }
        change(&items[index])
    }

    // MARK: - Sending

    var canSend: Bool { !isSending && items.contains { !$0.state.isFinal && $0.slotID != nil } }

    func send() {
        guard canSend else { return }
        isSending = true
        sendTask = Task { [weak self] in await self?.run() }
    }

    func cancel() { sendTask?.cancel() }

    private func run() async {
        defer { isSending = false; sendTask = nil; updateBadge() }
        let api: APIClient
        let uploader: TusUploader
        do { (api, uploader) = try await clients() } catch {
            message = error.localizedDescription
            return
        }
        var sent = 0, onRocky = 0, failed = 0
        let projectIDs = Set(items.filter { !$0.state.isFinal }.map(\.projectID))
        for projectID in projectIDs where manifests[projectID] == nil {
            manifests[projectID] = try? await api.manifest(projectID: projectID)
        }
        var pendingPerSlot: [String: Int] = [:]
        for item in items where !item.state.isFinal {
            if let slot = item.slotID { pendingPerSlot["\(item.projectID)|\(slot)", default: 0] += 1 }
        }

        for item in items where !item.state.isFinal {
            if Task.isCancelled { break }
            let slotsByID = Dictionary(uniqueKeysWithValues: slots(for: item.projectID).map { ($0.id, $0) })
            guard let slotID = item.slotID, let slot = slotsByID[slotID] else {
                update(item.id) { $0.state = .failed("Choose a slot") }
                failed += 1
                continue
            }
            if slot.multiple == false && (pendingPerSlot["\(item.projectID)|\(slotID)"] ?? 0) > 1 {
                update(item.id) { $0.state = .failed("“\(slot.label)” takes a single file") }
                failed += 1
                continue
            }
            let language = SlotSuggester.normalizeLanguage(item.language)
            if language != item.language { update(item.id) { $0.language = language } }
            if slot.isPerLanguage && language.isEmpty {
                update(item.id) { $0.state = .failed("Add the language (es-MX…)") }
                failed += 1
                continue
            }
            do {
                let sha = try await hash(item)
                update(item.id) { $0.sha256 = sha }
                // Rocky already has this content? Then it is registered, not sent again.
                update(item.id) { $0.state = .checking }
                let found = try await api.lookup(projectID: item.projectID, sha256: sha, size: item.size, name: item.name,
                                                 slot: slotID, language: slot.isPerLanguage ? language : nil,
                                                 operatorName: "argon-mac")
                if found.isOnRocky {
                    update(item.id) { $0.state = .alreadyOnRocky(found.status == "adopted" ? "Already on Rocky: registered" : "Already on Rocky") }
                    onRocky += 1
                    continue
                }
                let metadata = UploadMetadata(projectID: item.projectID, slot: slotID, filename: item.name, sha256: sha,
                                              operatorName: "argon-mac", language: slot.isPerLanguage ? language : nil)
                let total = max(item.size, 1)
                update(item.id) { $0.state = .uploading(0) }
                try await uploader.upload(file: item.url, size: item.size, metadata: metadata) { [weak self] done in
                    Task { @MainActor in self?.update(item.id) { $0.state = .uploading(Double(done) / Double(total)) } }
                }
                update(item.id) { $0.state = .done }
                sent += 1
            } catch is CancellationError {
                update(item.id) { $0.state = .ready }
                break
            } catch {
                update(item.id) { $0.state = .failed(error.localizedDescription) }
                failed += 1
            }
            updateBadge()
        }
        try? await Task.sleep(nanoseconds: 1_500_000_000)
        for projectID in projectIDs { manifests[projectID] = try? await api.manifest(projectID: projectID) }
        if sent + onRocky + failed > 0 {
            notify(sent: sent, onRocky: onRocky, failed: failed)
        }
    }

    private func hash(_ item: IngestItem) async throws -> String {
        if let known = item.sha256 { return known }
        update(item.id) { $0.state = .hashing(0) }
        let total = max(item.size, 1)
        let id = item.id
        let url = item.url
        return try await Task.detached(priority: .userInitiated) { [weak self] in
            try FileHasher.sha256(of: url) { done in
                Task { @MainActor in self?.update(id) { $0.state = .hashing(Double(done) / Double(total)) } }
            }
        }.value
    }

    // MARK: - Dock, notifications, saving

    private func updateBadge() {
        let count = pendingCount
        NSApp?.dockTile.badgeLabel = count > 0 ? String(count) : nil
    }

    private func notify(sent: Int, onRocky: Int, failed: Int) {
        let content = UNMutableNotificationContent()
        content.title = failed > 0 ? "Ingest finished with problems" : "Ingest finished"
        var parts = ["\(sent) sent to Rocky"]
        if onRocky > 0 { parts.append("\(onRocky) already there") }
        if failed > 0 { parts.append("\(failed) failed") }
        content.body = parts.joined(separator: " · ")
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    private func persist() {
        let keep = items.filter { !$0.state.isFinal }
        if let data = try? JSONEncoder().encode(keep) { UserDefaults.standard.set(data, forKey: Self.storeKey) }
    }
}

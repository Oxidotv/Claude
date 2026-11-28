import AppKit
import Foundation
import UniformTypeIdentifiers
import ArgonIngestCore

/// Un archivo en la cola de envío.
struct QueueItem: Identifiable, Equatable {
    enum State: Equatable {
        case ready
        case hashing(Double)
        case checking
        case uploading(Double)
        case done
        case alreadyOnRocky(String)
        case skipped(String)
        case failed(String)

        var isFinal: Bool {
            switch self {
            case .done, .skipped, .alreadyOnRocky: return true
            default: return false
            }
        }
    }

    let id = UUID()
    let url: URL
    let size: Int64
    var slotID: String?
    var language: String
    var state: State = .ready
    var sha256: String?

    var name: String { url.lastPathComponent }
}

@MainActor
final class AppModel: ObservableObject {
    @Published var projects: [Project] = []
    @Published var selectedProjectID: String? {
        didSet { if oldValue != selectedProjectID { selectedVersionID = nil; manifest = nil; Task { await loadManifest() } } }
    }
    @Published var selectedVersionID: String?
    @Published var manifest: Manifest?
    @Published var queue: [QueueItem] = []
    @Published var isSending = false
    @Published var isLoading = false
    @Published var errorMessage: String?
    @Published var searchText = ""
    @Published var showSettings = false

    private var sendTask: Task<Void, Never>?

    var selectedProject: Project? { projects.first { $0.id == selectedProjectID } }
    var slots: [Slot] { manifest?.slots ?? [] }
    var filteredProjects: [Project] {
        let query = searchText.trimmingCharacters(in: .whitespaces).lowercased()
        guard !query.isEmpty else { return projects }
        return projects.filter { $0.title.lowercased().contains(query) || $0.server_folder.lowercased().contains(query) }
    }
    var pendingCount: Int { queue.filter { !$0.state.isFinal }.count }

    // MARK: - Servidor

    private func clients() throws -> (APIClient, TusUploader) {
        guard let config = AppSettings.serverConfig() else { throw IngestError.notConfigured }
        let session = makeSession(for: config)
        return (APIClient(config: config, session: session),
                TusUploader(config: config, session: session, store: UserDefaultsUploadStore()))
    }

    func loadProjects() async {
        isLoading = true
        defer { isLoading = false }
        do {
            let (api, _) = try clients()
            projects = try await api.projects()
            errorMessage = nil
            if let selected = selectedProjectID, !projects.contains(where: { $0.id == selected }) {
                selectedProjectID = nil
            }
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func loadManifest() async {
        guard let projectID = selectedProjectID else { return }
        do {
            let (api, _) = try clients()
            let loaded = try await api.manifest(projectID: projectID)
            if selectedProjectID == projectID {
                manifest = loaded
                suggestMissingSlots()
            }
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    // MARK: - Cola

    func add(urls: [URL]) {
        let available = Set(slots.map(\.id))
        for url in urls {
            for file in expand(url) {
                guard !queue.contains(where: { $0.url == file }) else { continue }
                let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0
                let parents = relativeParents(of: file, under: url)
                let suggestion = SlotSuggester.suggest(fileName: file.lastPathComponent, parentFolders: parents,
                                                       availableSlots: available)
                queue.append(QueueItem(url: file, size: size, slotID: suggestion.slot, language: suggestion.language ?? ""))
            }
        }
    }

    /// Archivos añadidos antes de cargar el packing list: se les propone casilla al llegar.
    private func suggestMissingSlots() {
        let available = Set(slots.map(\.id))
        for index in queue.indices where queue[index].slotID == nil && !queue[index].state.isFinal {
            let suggestion = SlotSuggester.suggest(fileName: queue[index].name, availableSlots: available)
            queue[index].slotID = suggestion.slot
            if queue[index].language.isEmpty { queue[index].language = suggestion.language ?? "" }
        }
    }

    /// Carpetas recorridas de forma recursiva; se ignoran ocultos y paquetes del sistema.
    private func expand(_ url: URL) -> [URL] {
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory) else { return [] }
        guard isDirectory.boolValue else { return url.lastPathComponent.hasPrefix(".") ? [] : [url] }
        let enumerator = FileManager.default.enumerator(
            at: url, includingPropertiesForKeys: [.isRegularFileKey],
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
        let rest = parent.dropFirst(rootPath.count).split(separator: "/").map(String.init)
        return base + rest
    }

    func remove(_ ids: Set<QueueItem.ID>) {
        queue.removeAll { ids.contains($0.id) && !isActive($0) }
    }

    func clearFinished() {
        queue.removeAll { $0.state.isFinal }
    }

    private func isActive(_ item: QueueItem) -> Bool {
        switch item.state {
        case .hashing, .checking, .uploading: return isSending
        default: return false
        }
    }

    func update(_ id: QueueItem.ID, _ change: (inout QueueItem) -> Void) {
        guard let index = queue.firstIndex(where: { $0.id == id }) else { return }
        change(&queue[index])
    }

    // MARK: - Envío

    var canSend: Bool {
        !isSending && selectedProjectID != nil && queue.contains { !$0.state.isFinal && $0.slotID != nil }
    }

    func send() {
        guard canSend, let projectID = selectedProjectID else { return }
        let operatorEmail = AppSettings.operatorEmail.trimmingCharacters(in: .whitespaces)
        guard !operatorEmail.isEmpty else {
            errorMessage = "Indica tu email de operador en Ajustes antes de enviar."
            return
        }
        isSending = true
        sendTask = Task { [weak self] in
            await self?.runQueue(projectID: projectID, operatorEmail: operatorEmail)
        }
    }

    func cancel() {
        sendTask?.cancel()
    }

    private func runQueue(projectID: String, operatorEmail: String) async {
        defer { isSending = false; sendTask = nil }
        let api: APIClient
        let uploader: TusUploader
        do { (api, uploader) = try clients() } catch {
            errorMessage = error.localizedDescription
            return
        }
        let slotsByID = Dictionary(uniqueKeysWithValues: slots.map { ($0.id, $0) })
        let versionID = selectedVersionID

        // Casillas de un solo archivo (proxy, audio de diálogo, hoja de cast): no se envían
        // varios a la vez; el operador debe dejar uno solo.
        var pendingPerSlot: [String: Int] = [:]
        for item in queue where !item.state.isFinal {
            if let slotID = item.slotID { pendingPerSlot[slotID, default: 0] += 1 }
        }

        for item in queue where !item.state.isFinal {
            if Task.isCancelled { break }
            guard let slotID = item.slotID, let slot = slotsByID[slotID] else {
                update(item.id) { $0.state = .failed("Elige una casilla") }
                continue
            }
            if slot.multiple == false && (pendingPerSlot[slotID] ?? 0) > 1 {
                update(item.id) { $0.state = .failed("«\(slot.label)» admite un solo archivo: deja uno o cambia la casilla") }
                continue
            }
            let language = SlotSuggester.normalizeLanguage(item.language)
            if language != item.language { update(item.id) { $0.language = language } }
            if slot.isPerLanguage && language.isEmpty {
                update(item.id) { $0.state = .failed("Indica el idioma (p. ej. es-MX)") }
                continue
            }
            do {
                // 1) SHA-256 en el Mac (fuera del hilo principal)
                let sha = try await hash(item)
                update(item.id) { $0.sha256 = sha }
                // 2) ¿Rocky ya lo tiene? Se pregunta por la huella: busca en el packing list, en la
                //    carpeta del proyecto y en las rutas antiguas. Si ya está, NO se envía.
                update(item.id) { $0.state = .checking }
                let found = try await api.lookup(projectID: projectID, sha256: sha, size: item.size,
                                                 name: item.name, slot: slotID,
                                                 language: slot.isPerLanguage ? language : nil,
                                                 operatorName: operatorEmail)
                if found.isOnRocky {
                    let message = onRockyMessage(found, slotsByID: slotsByID)
                    update(item.id) { $0.state = .alreadyOnRocky(message) }
                    continue
                }
                // 3) Subida reanudable
                let metadata = UploadMetadata(
                    projectID: projectID, slot: slotID, filename: item.name, sha256: sha,
                    operatorName: operatorEmail,
                    language: slot.isPerLanguage ? language : nil,
                    versionID: versionID)
                let total = max(item.size, 1)
                update(item.id) { $0.state = .uploading(0) }
                try await uploader.upload(file: item.url, size: item.size, metadata: metadata) { [weak self] sent in
                    Task { @MainActor in self?.update(item.id) { $0.state = .uploading(Double(sent) / Double(total)) } }
                }
                update(item.id) { $0.state = .done }
            } catch is CancellationError {
                update(item.id) { $0.state = .ready }
                break
            } catch {
                update(item.id) { $0.state = .failed(error.localizedDescription) }
            }
        }
        // Rocky verifica y registra al terminar cada subida: se refresca el packing list.
        try? await Task.sleep(nanoseconds: 1_500_000_000)
        await loadManifest()
    }

    private func onRockyMessage(_ found: LookupResult, slotsByID: [String: Slot]) -> String {
        let label = found.slot.flatMap { slotsByID[$0]?.label } ?? found.slot ?? ""
        switch found.status {
        case "registered":
            return "Ya está en Rocky · \(label)"
        case "adopted":
            return "Ya estaba en Rocky: registrado en «\(label)» sin enviarlo"
        default:
            return "Ya está en Rocky (\(found.path ?? "otra carpeta")): no se envía"
        }
    }

    private func hash(_ item: QueueItem) async throws -> String {
        if let known = item.sha256 { return known }
        update(item.id) { $0.state = .hashing(0) }
        let total = max(item.size, 1)
        let id = item.id
        let url = item.url
        return try await Task.detached(priority: .userInitiated) {
            try FileHasher.sha256(of: url) { done in
                Task { @MainActor [weak self] in self?.update(id) { $0.state = .hashing(Double(done) / Double(total)) } }
            }
        }.value
    }

    // MARK: - Exportar packing list (memo de entrega)

    func exportCSV() {
        guard let project = selectedProject, let manifest else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "\(project.server_folder)-packing-list.csv"
        panel.allowedContentTypes = [.commaSeparatedText]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        var lines = ["group,slot,level,state,file,size_bytes,sha256,language,status,source,uploaded_by,received_at"]
        func field(_ value: String) -> String { "\"\(value.replacingOccurrences(of: "\"", with: "\"\""))\"" }
        for slot in manifest.slots {
            if slot.receivedFiles.isEmpty {
                lines.append([slot.group, slot.label, slot.level, slot.state ?? "missing", "", "", "", "", "", "", "", ""].map(field).joined(separator: ","))
            }
            for file in slot.receivedFiles {
                lines.append([slot.group, slot.label, slot.level, slot.state ?? "", file.rel_path, String(file.size ?? 0),
                              file.sha256 ?? "", file.language ?? "", file.status ?? "", file.source ?? "",
                              file.uploaded_by ?? "", file.received_at ?? ""].map(field).joined(separator: ","))
            }
        }
        do {
            try lines.joined(separator: "\n").write(to: url, atomically: true, encoding: .utf8)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

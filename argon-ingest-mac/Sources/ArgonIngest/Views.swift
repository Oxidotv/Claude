import AppKit
import SwiftUI
import UniformTypeIdentifiers
import ArgonIngestCore

// MARK: - Ventana principal

struct ContentView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        NavigationSplitView {
            ProjectSidebar()
                .navigationSplitViewColumnWidth(min: 220, ideal: 260)
        } detail: {
            if let project = model.selectedProject {
                ProjectDetailView(project: project)
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "film.stack").font(.system(size: 40)).foregroundStyle(.secondary)
                    Text("Elige un proyecto").font(.title3)
                    Text("Los archivos se envían a Rocky por la red de la oficina. Nada sale a Internet.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .toolbar {
            ToolbarItem(placement: .navigation) {
                Button {
                    model.showSettings = true
                } label: {
                    Label("Ajustes", systemImage: "gearshape")
                }
                .help("Servidor, token y operador")
            }
        }
        .task {
            // Primera apertura: se pide la configuración en lugar de mostrar un error.
            if AppSettings.serverConfig() == nil || AppSettings.operatorEmail.isEmpty {
                model.showSettings = true
            } else {
                await model.loadProjects()
            }
        }
        .sheet(isPresented: $model.showSettings) {
            SettingsView(inSheet: true)
                .environmentObject(model)
        }
        .alert("ArGON Ingest", isPresented: Binding(
            get: { model.errorMessage != nil && !model.showSettings },
            set: { if !$0 { model.errorMessage = nil } }
        )) {
            Button("Abrir ajustes") { model.errorMessage = nil; model.showSettings = true }
            Button("OK", role: .cancel) {}
        } message: {
            Text(model.errorMessage ?? "")
        }
    }
}

struct ProjectSidebar: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        List(selection: $model.selectedProjectID) {
            ForEach(model.filteredProjects) { project in
                VStack(alignment: .leading, spacing: 2) {
                    Text(project.title)
                    Text(project.server_folder).font(.caption).foregroundStyle(.secondary)
                }
                .tag(project.id)
            }
        }
        .searchable(text: $model.searchText, prompt: "Buscar proyecto")
        .overlay {
            if model.isLoading && model.projects.isEmpty { ProgressView() }
        }
        .toolbar {
            Button {
                Task { await model.loadProjects() }
            } label: {
                Label("Recargar proyectos", systemImage: "arrow.clockwise")
            }
        }
    }
}

// MARK: - Proyecto

struct ProjectDetailView: View {
    let project: Project
    @EnvironmentObject var model: AppModel

    var body: some View {
        VStack(spacing: 0) {
            header.padding()
            Divider()
            VSplitView {
                QueueView().frame(minHeight: 240)
                PackingListView().frame(minHeight: 220)
            }
        }
        .navigationTitle(project.title)
        .toolbar {
            ToolbarItemGroup {
                Button {
                    Task { await model.loadManifest() }
                } label: {
                    Label("Actualizar packing list", systemImage: "arrow.clockwise")
                }
                Button {
                    model.exportCSV()
                } label: {
                    Label("Exportar packing list", systemImage: "square.and.arrow.up")
                }
                .disabled(model.manifest == nil)
                if model.isSending {
                    Button {
                        model.cancel()
                    } label: {
                        Label("Detener", systemImage: "stop.circle")
                    }
                } else {
                    Button {
                        model.send()
                    } label: {
                        Label("Enviar al servidor", systemImage: "arrow.up.circle.fill")
                    }
                    .disabled(!model.canSend)
                    .keyboardShortcut(.return, modifiers: .command)
                }
            }
        }
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(project.title).font(.title2.bold())
                Text("Carpeta en Rocky: \(project.server_folder)").font(.callout).foregroundStyle(.secondary)
            }
            Spacer()
            Picker("Versión", selection: $model.selectedVersionID) {
                Text("Toda la obra").tag(String?.none)
                ForEach(project.versions ?? []) { version in
                    Text(version.displayName).tag(Optional(version.id))
                }
            }
            .frame(width: 280)
        }
    }
}

// MARK: - Cola de envío

struct QueueView: View {
    @EnvironmentObject var model: AppModel
    @State private var selection = Set<QueueItem.ID>()
    @State private var targeted = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Archivos para enviar").font(.headline)
                if model.pendingCount > 0 {
                    Text("\(model.pendingCount) pendientes").font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Añadir…", action: openPanel)
                Button("Quitar") { model.remove(selection); selection.removeAll() }
                    .disabled(selection.isEmpty || model.isSending)
                Button("Limpiar enviados") { model.clearFinished() }
                    .disabled(!model.queue.contains { $0.state.isFinal })
            }
            if model.queue.isEmpty {
                dropHint
            } else {
                table
            }
        }
        .padding()
        .onDrop(of: [UTType.fileURL], isTargeted: $targeted, perform: handleDrop)
        .overlay(
            RoundedRectangle(cornerRadius: 10)
                .stroke(Color.accentColor, lineWidth: 2)
                .padding(4)
                .opacity(targeted ? 1 : 0)
        )
    }

    private var dropHint: some View {
        VStack(spacing: 8) {
            Image(systemName: "square.and.arrow.down.on.square").font(.system(size: 34)).foregroundStyle(.secondary)
            Text("Arrastra aquí archivos o carpetas").font(.title3)
            Text("ArGON Ingest propone la casilla del packing list de cada archivo; revísala antes de enviar.")
                .font(.callout).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(RoundedRectangle(cornerRadius: 10).strokeBorder(style: StrokeStyle(lineWidth: 1, dash: [6])).foregroundStyle(.tertiary))
    }

    private var table: some View {
        Table(model.queue, selection: $selection) {
            TableColumn("Archivo") { item in
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.name).lineLimit(1).truncationMode(.middle)
                    Text(ByteCountFormatter.string(fromByteCount: item.size, countStyle: .file))
                        .font(.caption).foregroundStyle(.secondary)
                }
                .help(item.url.path)
            }
            .width(min: 220, ideal: 320)
            TableColumn("Casilla") { item in
                Picker("Casilla", selection: slotBinding(item.id)) {
                    Text("— Elegir —").tag(String?.none)
                    ForEach(model.slots) { slot in
                        Text("\(SlotGroup(rawValue: slot.group)?.title ?? slot.group) · \(slot.label)").tag(Optional(slot.id))
                    }
                }
                .labelsHidden()
                .disabled(model.isSending || model.slots.isEmpty)
            }
            .width(min: 200, ideal: 260)
            TableColumn("Idioma") { item in
                TextField("es-MX", text: languageBinding(item.id))
                    .disabled(model.isSending || !isPerLanguage(item))
            }
            .width(min: 70, ideal: 90)
            TableColumn("Estado") { item in
                StatusView(state: item.state)
            }
            .width(min: 160, ideal: 220)
        }
    }

    private func isPerLanguage(_ item: QueueItem) -> Bool {
        model.slots.first { $0.id == item.slotID }?.isPerLanguage ?? false
    }

    private func slotBinding(_ id: QueueItem.ID) -> Binding<String?> {
        Binding(
            get: { model.queue.first { $0.id == id }?.slotID },
            set: { value in model.update(id) { $0.slotID = value; if $0.state != .done { $0.state = .ready } } }
        )
    }

    private func languageBinding(_ id: QueueItem.ID) -> Binding<String> {
        Binding(
            get: { model.queue.first { $0.id == id }?.language ?? "" },
            set: { value in model.update(id) { $0.language = value } }
        )
    }

    private func openPanel() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Añadir"
        if panel.runModal() == .OK { model.add(urls: panel.urls) }
    }

    private func handleDrop(_ providers: [NSItemProvider]) -> Bool {
        for provider in providers {
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                guard let url else { return }
                Task { @MainActor in model.add(urls: [url]) }
            }
        }
        return true
    }
}

struct StatusView: View {
    let state: QueueItem.State

    var body: some View {
        switch state {
        case .ready:
            Text("Listo para enviar").foregroundStyle(.secondary)
        case let .hashing(progress):
            ProgressView(value: progress) { Text("Calculando SHA-256…").font(.caption) }
        case let .uploading(progress):
            ProgressView(value: progress) { Text("Enviando \(Int(progress * 100)) %").font(.caption) }
        case .checking:
            Label("Buscando en Rocky…", systemImage: "magnifyingglass").foregroundStyle(.secondary)
        case .done:
            Label("Recibido y verificado", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
        case let .alreadyOnRocky(message):
            Label(message, systemImage: "checkmark.seal.fill").foregroundStyle(.blue).help(message).lineLimit(2)
        case let .skipped(reason):
            Label(reason, systemImage: "equal.circle").foregroundStyle(.secondary)
        case let .failed(reason):
            Label(reason, systemImage: "xmark.octagon.fill").foregroundStyle(.red).help(reason).lineLimit(2)
        }
    }
}

// MARK: - Packing list

struct PackingListView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Packing list en Rocky").font(.headline)
                Spacer()
                if let summary = model.manifest?.summary {
                    Text(summaryText(summary))
                        .font(.callout)
                        .foregroundStyle((summary.required_missing ?? 0) > 0 ? Color.orange : Color.secondary)
                }
            }
            if let manifest = model.manifest {
                List {
                    ForEach(SlotGroup.allCases, id: \.self) { group in
                        let groupSlots = manifest.slots.filter { $0.group == group.rawValue }
                        if !groupSlots.isEmpty {
                            Section(group.title) {
                                ForEach(groupSlots) { slot in SlotRow(slot: slot) }
                            }
                        }
                    }
                    if let pending = manifest.inbox_pending, !pending.isEmpty {
                        Section("Pendiente en la bandeja de entrada (Media Shuttle)") {
                            ForEach(pending, id: \.self) { item in
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(item.path).font(.system(.body, design: .monospaced))
                                    Text(item.reason).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }
            } else {
                ProgressView("Cargando packing list…").frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .padding()
    }

    private func summaryText(_ summary: ManifestSummary) -> String {
        let received = summary.received_slots ?? 0
        let total = summary.total_slots ?? 0
        let missing = summary.required_missing ?? 0
        let required = missing > 0 ? "faltan \(missing) obligatorias" : "obligatorias completas"
        return "\(received) de \(total) casillas · \(summary.files ?? 0) archivos · \(required)"
    }
}

struct SlotRow: View {
    let slot: Slot

    var body: some View {
        DisclosureGroup {
            ForEach(slot.receivedFiles, id: \.rel_path) { file in
                HStack {
                    Text(file.fileName).font(.system(.callout, design: .monospaced)).lineLimit(1).truncationMode(.middle)
                    if let language = file.language, !language.isEmpty {
                        Text(language).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(ByteCountFormatter.string(fromByteCount: file.size ?? 0, countStyle: .file))
                        .font(.caption).foregroundStyle(.secondary)
                    Text(file.uploaded_by ?? "").font(.caption).foregroundStyle(.secondary)
                }
                .help(file.sha256.map { "SHA-256 \($0)" } ?? "")
            }
        } label: {
            HStack {
                Image(systemName: icon).foregroundStyle(color)
                Text(slot.label)
                if slot.restricted == true { Image(systemName: "lock.fill").foregroundStyle(.secondary) }
                Spacer()
                Text(levelText).font(.caption).foregroundStyle(slot.level == "required" ? Color.primary : Color.secondary)
                Text("\(slot.receivedFiles.count)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
        }
    }

    private var icon: String {
        switch slot.state {
        case "received": return "checkmark.circle.fill"
        case "attention": return "exclamationmark.triangle.fill"
        default: return "circle.dashed"
        }
    }

    private var color: Color {
        switch slot.state {
        case "received": return .green
        case "attention": return .orange
        default: return slot.level == "required" ? .red : .secondary
        }
    }

    private var levelText: String {
        switch slot.level {
        case "required": return "Obligatoria"
        case "recommended": return "Recomendada"
        default: return "Opcional"
        }
    }
}

// MARK: - Ajustes

struct SettingsView: View {
    var inSheet = false
    @EnvironmentObject var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var serverURL = AppSettings.serverURL
    @State private var token = AppSettings.token
    @State private var operatorEmail = AppSettings.operatorEmail
    @State private var allowSelfSigned = AppSettings.allowSelfSigned

    private var complete: Bool {
        !serverURL.trimmingCharacters(in: .whitespaces).isEmpty
            && !token.trimmingCharacters(in: .whitespaces).isEmpty
            && !operatorEmail.trimmingCharacters(in: .whitespaces).isEmpty
    }

    var body: some View {
        Form {
            if inSheet {
                Text("Configura la conexión con Rocky").font(.title3.bold())
                Text("Solo hace falta la primera vez. Los archivos viajan por la red de la oficina; nada sale a Internet.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            TextField("Servidor (Rocky)", text: $serverURL, prompt: Text("https://192.168.2.2/"))
            SecureField("Token de ingesta", text: $token)
            TextField("Tu email (operador)", text: $operatorEmail, prompt: Text("nombre@oxido.tv"))
            Toggle("Aceptar el certificado propio de la red de la oficina", isOn: $allowSelfSigned)
            Text("El token lo da quien administra Rocky (ARGON_INGEST_TOKEN). Se guarda en el Llavero de macOS.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Spacer()
                if inSheet {
                    Button("Cancelar", role: .cancel) { dismiss() }
                        .keyboardShortcut(.cancelAction)
                }
                Button("Guardar y probar conexión") {
                    AppSettings.serverURL = serverURL.trimmingCharacters(in: .whitespaces)
                    AppSettings.token = token.trimmingCharacters(in: .whitespaces)
                    AppSettings.operatorEmail = operatorEmail.trimmingCharacters(in: .whitespaces)
                    AppSettings.allowSelfSigned = allowSelfSigned
                    model.showSettings = false
                    Task { await model.loadProjects() }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(!complete)
            }
        }
        .padding(20)
        .frame(width: 520)
    }
}

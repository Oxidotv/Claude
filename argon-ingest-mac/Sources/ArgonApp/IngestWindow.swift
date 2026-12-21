import AppKit
import SwiftUI
import UniformTypeIdentifiers
import ArgonIngestCore

/// Native Ingest: drop files or whole delivery folders, check each one's slot, send.
/// Sending goes on with this window closed; the Dock icon shows how many files are left.
struct IngestWindow: View {
    @ObservedObject var queue: IngestQueue
    @State private var selection = Set<IngestItem.ID>()
    @State private var dropTargeted = false

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            if queue.items.isEmpty {
                dropZone
            } else {
                list
            }
            Divider()
            footer
        }
        .onDrop(of: [.fileURL], isTargeted: $dropTargeted) { providers in
            loadDropped(providers)
            return queue.project != nil
        }
        .navigationTitle(queue.project.map { "Ingest · \($0.title)" } ?? "Ingest")
    }

    private var header: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(queue.project?.title ?? "No project chosen").font(.headline)
                Text(queue.project == nil
                     ? "Open a project in ArGON, go to Ingest and click “Open native Ingest”."
                     : "Files go to this project's folders on Rocky. Rocky checks each one's SHA-256.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Button("Add Files or Folders…", action: choose)
                .disabled(queue.project == nil)
        }
        .padding(12)
    }

    private var dropZone: some View {
        VStack(spacing: 8) {
            Image(systemName: "tray.and.arrow.down").font(.system(size: 34)).foregroundStyle(.secondary)
            Text("Drop files or a whole delivery folder here").font(.title3)
            Text("Each file gets a suggested slot from its name and folder. Files Rocky already has are not sent again.")
                .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(30)
        .background(dropTargeted ? Color.accentColor.opacity(0.08) : Color.clear)
    }

    private var list: some View {
        Table(queue.items, selection: $selection) {
            TableColumn("File") { item in
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.name).lineLimit(1).truncationMode(.middle)
                    Text("\(item.projectTitle) · \(ByteCountFormatter.string(fromByteCount: item.size, countStyle: .file))")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            .width(min: 200, ideal: 300)
            TableColumn("Slot") { item in
                SlotPicker(queue: queue, item: item)
            }
            .width(min: 160, ideal: 220)
            TableColumn("Language") { item in
                LanguageField(queue: queue, item: item)
            }
            .width(70)
            TableColumn("Status") { item in
                StatusView(state: item.state)
            }
            .width(min: 140, ideal: 200)
        }
        .contextMenu(forSelectionType: IngestItem.ID.self) { ids in
            Button("Remove from Queue") { queue.remove(ids) }
            Button("Show in Finder") {
                let urls = queue.items.filter { ids.contains($0.id) }.map(\.url)
                NSWorkspace.shared.activateFileViewerSelecting(urls)
            }
        }
        .onDeleteCommand { queue.remove(selection) }
    }

    private var footer: some View {
        HStack(spacing: 10) {
            if let message = queue.message {
                Label(message, systemImage: "exclamationmark.triangle").foregroundStyle(.orange).lineLimit(2)
            } else {
                Text(queue.pendingCount == 0 ? "Nothing waiting" : "\(queue.pendingCount) waiting to send")
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Button("Clear Sent") { queue.clearFinished() }
                .disabled(!queue.items.contains { $0.state.isFinal })
            if queue.isSending {
                Button("Stop") { queue.cancel() }
                ProgressView().controlSize(.small)
            } else {
                Button("Send to Rocky") { queue.send() }
                    .keyboardShortcut(.return, modifiers: .command)
                    .buttonStyle(.borderedProminent)
                    .disabled(!queue.canSend)
            }
        }
        .padding(12)
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Add"
        if panel.runModal() == .OK { queue.add(urls: panel.urls) }
    }

    private func loadDropped(_ providers: [NSItemProvider]) {
        for provider in providers {
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                guard let url else { return }
                Task { @MainActor in queue.add(urls: [url]) }
            }
        }
    }
}

private struct SlotPicker: View {
    @ObservedObject var queue: IngestQueue
    let item: IngestItem

    var body: some View {
        let slots = queue.slots(for: item.projectID)
        Picker("", selection: Binding(
            get: { item.slotID ?? "" },
            set: { value in queue.update(item.id) { $0.slotID = value.isEmpty ? nil : value; if case .failed = $0.state { $0.state = .ready } } }
        )) {
            Text("Choose…").tag("")
            ForEach(SlotGroup.allCases, id: \.self) { group in
                let inGroup = slots.filter { $0.group == group.rawValue }
                if !inGroup.isEmpty {
                    Section(group.title) {
                        ForEach(inGroup) { slot in Text(slot.label).tag(slot.id) }
                    }
                }
            }
        }
        .labelsHidden()
        .disabled(item.state.isFinal || queue.isSending)
    }
}

private struct LanguageField: View {
    @ObservedObject var queue: IngestQueue
    let item: IngestItem

    var body: some View {
        let perLanguage = queue.slots(for: item.projectID).first { $0.id == item.slotID }?.isPerLanguage ?? false
        if perLanguage {
            TextField("es-MX", text: Binding(
                get: { item.language },
                set: { value in queue.update(item.id) { $0.language = value; if case .failed = $0.state { $0.state = .ready } } }
            ))
            .textFieldStyle(.roundedBorder)
            .disabled(item.state.isFinal || queue.isSending)
        } else {
            Text("—").foregroundStyle(.tertiary)
        }
    }
}

private struct StatusView: View {
    let state: IngestItem.State

    var body: some View {
        switch state {
        case .ready:
            Text("Ready").foregroundStyle(.secondary)
        case .hashing(let fraction):
            ProgressView(value: fraction) { Text("Checksum \(Int(fraction * 100))%").font(.caption) }
        case .checking:
            Text("Asking Rocky…").foregroundStyle(.secondary)
        case .uploading(let fraction):
            ProgressView(value: fraction) { Text("Sending \(Int(fraction * 100))%").font(.caption) }
        case .done:
            Label("Sent", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
        case .alreadyOnRocky(let message):
            Label(message, systemImage: "checkmark.circle").foregroundStyle(.secondary)
        case .failed(let message):
            Label(message, systemImage: "xmark.octagon.fill").foregroundStyle(.red).lineLimit(2).help(message)
        }
    }
}

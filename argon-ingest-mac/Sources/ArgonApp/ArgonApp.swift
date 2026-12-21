import SwiftUI

/// ArGON for macOS: the whole of ArGON in its own window, talking only to Rocky on the
/// office network. Phase 2 adds the native Ingest (folders, background uploads).
@main
struct ArgonApp: App {
    @StateObject private var browser = ArgonBrowser()
    @StateObject private var queue = IngestQueue()

    var body: some Scene {
        WindowGroup {
            MainView(browser: browser, queue: queue)
                .frame(minWidth: 1000, minHeight: 640)
                .onAppear { queue.sessionToken = { [browser] in await browser.sessionToken() } }
        }
        .windowToolbarStyle(.unifiedCompact)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Go") {
                Button("Projects") { browser.goHome() }
                    .keyboardShortcut("1", modifiers: .command)
                Divider()
                Button("Back") { browser.back() }
                    .keyboardShortcut("[", modifiers: .command)
                    .disabled(!browser.canGoBack)
                Button("Forward") { browser.forward() }
                    .keyboardShortcut("]", modifiers: .command)
                    .disabled(!browser.canGoForward)
                Divider()
                Button("Reload") { browser.reload() }
                    .keyboardShortcut("r", modifiers: .command)
            }
            CommandMenu("Ingest") {
                IngestMenuButton()
            }
            CommandGroup(after: .toolbar) {
                Button("Zoom In") { browser.zoom(0.1) }
                    .keyboardShortcut("+", modifiers: .command)
                Button("Zoom Out") { browser.zoom(-0.1) }
                    .keyboardShortcut("-", modifiers: .command)
                Button("Actual Size") { browser.resetZoom() }
                    .keyboardShortcut("0", modifiers: .command)
                Divider()
            }
        }

        Window("Ingest", id: "ingest") {
            IngestWindow(queue: queue)
                .frame(minWidth: 820, minHeight: 480)
        }

        Settings {
            SettingsView(browser: browser)
        }
    }
}

struct IngestMenuButton: View {
    @Environment(\.openWindow) private var openWindow
    var body: some View {
        Button("Show Ingest Queue") { openWindow(id: "ingest") }
            .keyboardShortcut("i", modifiers: [.command, .shift])
    }
}

struct MainView: View {
    @ObservedObject var browser: ArgonBrowser
    @ObservedObject var queue: IngestQueue
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        ZStack {
            ArgonWebView(browser: browser)
            if let problem = browser.unreachable {
                UnreachableView(problem: problem) { browser.reload() }
            }
        }
        .navigationTitle(browser.title)
        .onChange(of: browser.ingestRequest) { request in
            guard let request else { return }
            queue.open(projectID: request.projectID, title: request.title)
            openWindow(id: "ingest")
        }
        .toolbar {
            ToolbarItemGroup(placement: .navigation) {
                Button { browser.back() } label: { Image(systemName: "chevron.left") }
                    .disabled(!browser.canGoBack)
                    .help("Back")
                Button { browser.forward() } label: { Image(systemName: "chevron.right") }
                    .disabled(!browser.canGoForward)
                    .help("Forward")
            }
            ToolbarItem(placement: .primaryAction) {
                if browser.isLoading {
                    ProgressView().controlSize(.small)
                } else {
                    Button { browser.reload() } label: { Image(systemName: "arrow.clockwise") }
                        .help("Reload")
                }
            }
        }
    }
}

/// Off the office network, or Rocky is down.
struct UnreachableView: View {
    let problem: String
    let retry: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: "wifi.exclamationmark")
                .font(.system(size: 32))
                .foregroundStyle(.secondary)
            Text("Rocky can't be reached")
                .font(.headline)
            Text("ArGON on the Mac works on the office network. Check that you're connected, then try again.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 380)
            Text(problem)
                .font(.caption.monospaced())
                .foregroundStyle(.tertiary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
            Button("Try again", action: retry)
                .keyboardShortcut(.defaultAction)
        }
        .padding(32)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .windowBackgroundColor))
    }
}

struct SettingsView: View {
    @ObservedObject var browser: ArgonBrowser
    @AppStorage(ArgonServer.key) private var server = ArgonServer.defaultURL
    @State private var draft = ""
    @State private var error = ""

    var body: some View {
        Form {
            TextField("Rocky address", text: $draft)
                .font(.body.monospaced())
            Text("ArGON on Rocky, on the office network. Default: \(ArgonServer.defaultURL)")
                .font(.caption)
                .foregroundStyle(.secondary)
            if !error.isEmpty {
                Text(error).font(.caption).foregroundStyle(.red)
            }
            HStack {
                Button("Use default") { draft = ArgonServer.defaultURL }
                Spacer()
                Button("Save and open") {
                    guard let url = URL(string: draft.trimmingCharacters(in: .whitespaces)),
                          url.scheme == "https", url.host != nil else {
                        error = "Enter an https:// address, like \(ArgonServer.defaultURL)"
                        return
                    }
                    error = ""
                    server = url.absoluteString
                    browser.goHome()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 460)
        .onAppear { draft = server }
    }
}

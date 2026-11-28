import AppKit
import SwiftUI

@main
struct ArgonIngestApp: App {
    @StateObject private var model = AppModel()

    init() {
        // Necesario cuando se ejecuta con `swift run` (sin paquete .app).
        NSApplication.shared.setActivationPolicy(.regular)
    }

    var body: some Scene {
        WindowGroup("ArGON Ingest") {
            ContentView()
                .environmentObject(model)
                .frame(minWidth: 1040, minHeight: 680)
        }
        Settings {
            SettingsView()
                .environmentObject(model)
        }
    }
}

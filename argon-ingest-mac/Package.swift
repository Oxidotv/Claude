// swift-tools-version:5.9
// ArGON Ingest para macOS. Abrir esta carpeta en Xcode (File › Open…) o compilar con
// scripts/build-app.sh para obtener "ArGON Ingest.app".
import PackageDescription

let package = Package(
    name: "ArgonIngest",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "ArgonIngest", targets: ["ArgonIngest"]),
        // ArGON para macOS: todo ArGON en su ventana (Rocky, red local). Fase 2: Ingest nativo.
        .executable(name: "ArgonApp", targets: ["ArgonApp"]),
        .library(name: "ArgonIngestCore", targets: ["ArgonIngestCore"]),
    ],
    targets: [
        // Lógica sin interfaz: modelos, API de Rocky, hash SHA-256, subidas tus, sugerencia de casillas.
        .target(name: "ArgonIngestCore"),
        // Interfaz SwiftUI.
        .executableTarget(name: "ArgonIngest", dependencies: ["ArgonIngestCore"]),
        .executableTarget(name: "ArgonApp", dependencies: ["ArgonIngestCore"]),
        .testTarget(name: "ArgonIngestCoreTests", dependencies: ["ArgonIngestCore"]),
    ]
)

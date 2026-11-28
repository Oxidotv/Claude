import Foundation

// Modelos del contrato de Rocky (ver rocky-ingest/README.md · "Contrato para la app de Mac").
// Los nombres de campo siguen el JSON tal cual (snake_case).

public struct ProjectVersion: Codable, Hashable, Identifiable {
    public let id: String
    public let version_number: Int?
    public let label: String?
    public let state: String?

    public var displayName: String {
        let number = version_number.map { "v\($0)" } ?? "v?"
        if let label, !label.isEmpty { return "\(number) · \(label)" }
        return number
    }
}

public struct Project: Codable, Hashable, Identifiable {
    public let id: String
    public let title: String
    public let server_folder: String
    public let fps: String?
    public let start_tc: String?
    public let status: String?
    public let versions: [ProjectVersion]?
}

public struct ManifestFile: Codable, Hashable {
    public let id: String?
    public let rel_path: String
    public let original_name: String?
    public let size: Int64?
    public let sha256: String?
    public let language: String?
    public let version_id: String?
    public let status: String?
    public let source: String?
    public let uploaded_by: String?
    public let received_at: String?

    public var fileName: String { rel_path.split(separator: "/").last.map(String.init) ?? rel_path }
}

public struct Slot: Codable, Hashable, Identifiable {
    public let id: String
    public let group: String
    public let label: String
    public let folder: String
    public let level: String
    public let multiple: Bool?
    public let per_language: Bool?
    public let restricted: Bool?
    public let exts: [String]?
    public let state: String?
    public let files: [ManifestFile]?

    public var isPerLanguage: Bool { per_language ?? false }
    public var receivedFiles: [ManifestFile] { files ?? [] }
}

public struct ManifestSummary: Codable, Hashable {
    public let required_missing: Int?
    public let received_slots: Int?
    public let total_slots: Int?
    public let files: Int?
}

public struct InboxPending: Codable, Hashable {
    public let delivery: String?
    public let path: String
    public let reason: String
}

public struct Manifest: Codable {
    public let slots: [Slot]
    public let summary: ManifestSummary?
    public let inbox_pending: [InboxPending]?

    /// ¿Ya está en Rocky un archivo con este contenido en esta casilla?
    public func alreadyReceived(slotID: String, sha256: String) -> Bool {
        slots.first { $0.id == slotID }?.receivedFiles.contains {
            $0.sha256 == sha256 && $0.status != "rejected" && $0.status != "missing_on_disk"
        } ?? false
    }
}

struct ProjectsResponse: Codable {
    let projects: [Project]
}

/// Respuesta de Rocky a "¿ya tienes este archivo?" (POST /ingest/api/projects/<id>/lookup).
public struct LookupResult: Codable, Hashable {
    /// registered: ya está en el packing list · adopted: estaba en Rocky y se registró sin enviarlo ·
    /// found: está en Rocky pero no se pudo registrar · absent: hay que enviarlo
    public let sha256: String
    public let status: String
    public let slot: String?
    public let rel_path: String?
    public let path: String?
    public let from: String?

    public var isOnRocky: Bool { status != "absent" }
}

struct LookupRequestItem: Codable {
    let sha256: String
    let size: Int64
    let name: String
    let slot: String
    let language: String?
}

struct LookupRequest: Codable {
    let files: [LookupRequestItem]
    let operator_: String

    enum CodingKeys: String, CodingKey {
        case files
        case operator_ = "operator"
    }
}

struct LookupResponse: Codable {
    let results: [LookupResult]
}

public enum SlotGroup: String, CaseIterable {
    case picture, color, sound, subs, docs, legal, promo

    public var title: String {
        switch self {
        case .picture: return "Imagen"
        case .color: return "Color"
        case .sound: return "Sonido"
        case .subs: return "Subtítulos"
        case .docs: return "Documentos"
        case .legal: return "Legal"
        case .promo: return "Promoción"
        }
    }
}

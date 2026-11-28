import Foundation
#if canImport(CryptoKit)
import CryptoKit
#endif

/// SHA-256 calculado en el Mac ANTES de enviar. Rocky lo recalcula al recibir y, si no
/// coincide, rechaza el archivo: así se garantiza que la copia en el servidor es idéntica.
public enum FileHasher {
    public static let chunkSize = 8 * 1024 * 1024

    #if canImport(CryptoKit)
    public static func sha256(of url: URL, progress: ((Int64) -> Void)? = nil) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        var done: Int64 = 0
        while true {
            let finished: Bool = try autoreleasepool {
                guard let data = try handle.read(upToCount: chunkSize), !data.isEmpty else { return true }
                hasher.update(data: data)
                done += Int64(data.count)
                return false
            }
            if finished { break }
            progress?(done)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }
    #endif

    public static func hex(_ bytes: [UInt8]) -> String {
        bytes.map { String(format: "%02x", $0) }.joined()
    }
}

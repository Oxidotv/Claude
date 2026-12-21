import Foundation
import Security

/// Rocky's own root certificate ("Caddy Local Authority - 2026 ECC Root", expires 2036-09-20,
/// SHA-256 1C:31:02:AA:…:7B:CA). It is public: it only lets this app recognise Rocky.
/// The app trusts it ONLY for the configured Rocky host, and nothing else changes on the Mac.
enum RockyTrust {
    static let rootCertificateDER = Data(base64Encoded: "MIIBozCCAUmgAwIBAgIQZYhPbjhw5dOsXkgAs67U0TAKBggqhkjOPQQDAjAwMS4wLAYDVQQDEyVDYWRkeSBMb2NhbCBBdXRob3JpdHkgLSAyMDI2IEVDQyBSb290MB4XDTI2MTExMjAzMjYzNFoXDTM2MDkyMDAzMjYzNFowMDEuMCwGA1UEAxMlQ2FkZHkgTG9jYWwgQXV0aG9yaXR5IC0gMjAyNiBFQ0MgUm9vdDBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABEzCmtWZWKAJX22mKZVdxckkbp78MHzQ64nnvD9MEtZDQFsiHAQfOiHL/4tspyIM/s8HFZNgY22P4n8T+fgdjACjRTBDMA4GA1UdDwEB/wQEAwIBBjASBgNVHRMBAf8ECDAGAQH/AgEBMB0GA1UdDgQWBBTgQa0XCSYFGP+5DHN5OoRc7MGrMTAKBggqhkjOPQQDAgNIADBFAiEA+p5pqmUhrgFXAfjCRPizrgBXCYAx6nm6AYNChK2lOU8CIBElu6b7Ks0oUKh0PjQNMvXpEOdN5vTbC/s/pXbDpXaI")!

    static let anchor: SecCertificate? = SecCertificateCreateWithData(nil, rootCertificateDER as CFData)

    /// True when the server's certificate chains to Rocky's root (or to a root the Mac already trusts).
    static func evaluate(_ trust: SecTrust, host: String) -> Bool {
        var error: CFError?
        if SecTrustEvaluateWithError(trust, &error) { return true }
        guard let anchor else { return false }
        SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, host as CFString))
        SecTrustSetAnchorCertificates(trust, [anchor] as CFArray)
        SecTrustSetAnchorCertificatesOnly(trust, true)
        return SecTrustEvaluateWithError(trust, &error)
    }
}

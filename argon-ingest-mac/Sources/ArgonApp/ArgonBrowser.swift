import AppKit
import SwiftUI
import UserNotifications
import WebKit

/// Where ArGON lives. Rocky on the office network by default; changeable in Settings (⌘,).
enum ArgonServer {
    static let defaultURL = "https://192.168.2.2:8443/"
    static let key = "argonServerURL"

    static var url: URL {
        let raw = UserDefaults.standard.string(forKey: key) ?? defaultURL
        return URL(string: raw) ?? URL(string: defaultURL)!
    }
}

/// The ArGON page and its state, shared by the window and the menu commands.
@MainActor
final class ArgonBrowser: NSObject, ObservableObject {
    @Published var title = "ArGON"
    @Published var isLoading = false
    @Published var canGoBack = false
    @Published var canGoForward = false
    @Published var unreachable: String?
    /// The Ingest page asked for the native Ingest window (phase 2).
    @Published var ingestRequest: IngestRequest?

    let webView: WKWebView
    private var observations: [NSKeyValueObservation] = []

    override init() {
        let configuration = WKWebViewConfiguration()
        // Same session store across launches: you stay signed in, as in a browser.
        configuration.websiteDataStore = .default()
        // The web app can tell it runs inside the Mac app (for the native Ingest, phase 2).
        configuration.applicationNameForUserAgent = "ArGON-Mac/0.1"
        configuration.preferences.isElementFullscreenEnabled = true
        let bridge = IngestBridge()
        configuration.userContentController.add(bridge, name: "argonIngest")
        webView = WKWebView(frame: .zero, configuration: configuration)
        webView.allowsBackForwardNavigationGestures = true
        webView.allowsMagnification = true
        super.init()
        bridge.browser = self
        webView.navigationDelegate = self
        webView.uiDelegate = self
        observations = [
            webView.observe(\.title) { [weak self] view, _ in
                Task { @MainActor in self?.title = view.title?.isEmpty == false ? view.title! : "ArGON" }
            },
            webView.observe(\.isLoading) { [weak self] view, _ in
                Task { @MainActor in self?.isLoading = view.isLoading }
            },
            webView.observe(\.canGoBack) { [weak self] view, _ in
                Task { @MainActor in self?.canGoBack = view.canGoBack }
            },
            webView.observe(\.canGoForward) { [weak self] view, _ in
                Task { @MainActor in self?.canGoForward = view.canGoForward }
            },
        ]
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        goHome()
    }

    var host: String? { ArgonServer.url.host }

    /// The signed-in ArGON session (the web app keeps it in this page's local storage).
    /// The native Ingest uses it so Rocky knows who sends each file.
    func sessionToken() async -> String? {
        let value = try? await webView.evaluateJavaScript("window.localStorage.getItem('base44_access_token')")
        guard var token = value as? String, !token.isEmpty else { return nil }
        if token.hasPrefix("\""), let data = token.data(using: .utf8),
           let decoded = try? JSONDecoder().decode(String.self, from: data) { token = decoded }
        return token
    }

    func goHome() {
        unreachable = nil
        webView.load(URLRequest(url: ArgonServer.url))
    }

    func reload() {
        unreachable = nil
        if webView.url == nil { goHome() } else { webView.reload() }
    }

    func back() { webView.goBack() }
    func forward() { webView.goForward() }
    func zoom(_ step: CGFloat) { webView.pageZoom = max(0.5, min(2.0, webView.pageZoom + step)) }
    func resetZoom() { webView.pageZoom = 1 }

    /// Pages of ArGON stay in the app; anything else opens in the default browser.
    fileprivate func isArgon(_ url: URL?) -> Bool {
        guard let url else { return false }
        if url.scheme == "about" || url.scheme == "blob" || url.scheme == "data" { return true }
        return url.host == host && url.port == ArgonServer.url.port
    }

    fileprivate func notify(_ title: String, _ body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }
}

// MARK: - Navigation, certificate and downloads

extension ArgonBrowser: WKNavigationDelegate {
    func webView(_ webView: WKWebView, respondTo challenge: URLAuthenticationChallenge) async
        -> (URLSession.AuthChallengeDisposition, URLCredential?) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = space.serverTrust else {
            return (.performDefaultHandling, nil)
        }
        // Only Rocky, and only with Rocky's own certificate. Anything else: the system decides.
        if space.host == host, RockyTrust.evaluate(trust, host: space.host) {
            return (.useCredential, URLCredential(trust: trust))
        }
        return (.performDefaultHandling, nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        if action.shouldPerformDownload { return .download }
        guard let url = action.request.url else { return .cancel }
        if isArgon(url) { return .allow }
        if action.targetFrame?.isMainFrame != false {
            NSWorkspace.shared.open(url)
            return .cancel
        }
        return .allow
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        if let http = response.response as? HTTPURLResponse,
           (http.value(forHTTPHeaderField: "Content-Disposition") ?? "").lowercased().hasPrefix("attachment") {
            return .download
        }
        return response.canShowMIMEType ? .allow : .download
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain, nsError.code == NSURLErrorCancelled { return }
        if nsError.domain == "WebKitErrorDomain", nsError.code == 102 { return } // became a download
        unreachable = nsError.localizedDescription
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        unreachable = nil
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }
}

extension ArgonBrowser: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String) async -> URL? {
        let folder = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let name = suggestedFilename.isEmpty ? "ArGON-export" : suggestedFilename
        let base = (name as NSString).deletingPathExtension
        let ext = (name as NSString).pathExtension
        var target = folder.appendingPathComponent(name)
        var n = 2
        while FileManager.default.fileExists(atPath: target.path) {
            target = folder.appendingPathComponent(ext.isEmpty ? "\(base) \(n)" : "\(base) \(n).\(ext)")
            n += 1
        }
        return target
    }

    func downloadDidFinish(_ download: WKDownload) {
        notify("Download finished", "Saved in Downloads.")
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        notify("Download failed", error.localizedDescription)
    }
}

// MARK: - File pickers, dialogs and new windows

extension ArgonBrowser: WKUIDelegate {
    /// <input type="file"> (Ingest's "click to choose").
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.begin { result in completionHandler(result == .OK ? panel.urls : nil) }
    }

    /// target="_blank": ArGON pages open here, everything else in the default browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if isArgon(url) { webView.load(action.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async -> Bool {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        return alert.runModal() == .alertFirstButtonReturn
    }
}

/// WKWebView inside SwiftUI.
struct ArgonWebView: NSViewRepresentable {
    let browser: ArgonBrowser
    func makeNSView(context: Context) -> WKWebView { browser.webView }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct IngestRequest: Equatable {
    let projectID: String
    let title: String
    let nonce = UUID()
}

/// Messages from the ArGON page: window.webkit.messageHandlers.argonIngest.postMessage({projectId, title}).
/// Only pages from Rocky are listened to.
final class IngestBridge: NSObject, WKScriptMessageHandler {
    weak var browser: ArgonBrowser?

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let browser, message.frameInfo.isMainFrame,
              message.frameInfo.securityOrigin.host == ArgonServer.url.host,
              let body = message.body as? [String: Any],
              let projectID = body["projectId"] as? String, !projectID.isEmpty else { return }
        let title = body["title"] as? String ?? "Project"
        Task { @MainActor in browser.ingestRequest = IngestRequest(projectID: projectID, title: title) }
    }
}

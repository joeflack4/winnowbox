import Capacitor
import WebKit

/// The only thing the app itself stores: the address.
enum Saved {
    static var address: String? {
        get { Address.origin(UserDefaults.standard.string(forKey: "address")) }
        set { UserDefaults.standard.set(newValue, forKey: "address") }
    }

    /// The sign-in cookie stays on this device: it is left out of iCloud and computer backups.
    static func keepOutOfBackups() {
        guard let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first else { return }
        for name in ["WebKit", "Cookies"] {
            var folder = library.appendingPathComponent(name, isDirectory: true)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try? folder.setResourceValues(values)
        }
    }
}

/// The setup screen (www/), where the address is entered or changed.
class SetupViewController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(ShellPlugin())
    }

    override var preferredStatusBarStyle: UIStatusBarStyle { .lightContent }
}

/// What the bundled setup screen can do. Your Winnowbox's pages load elsewhere and never see this.
@objc(ShellPlugin)
class ShellPlugin: CAPPlugin, CAPBridgedPlugin {
    let identifier = "ShellPlugin"
    let jsName = "Shell"
    let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "saved", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "open", returnType: CAPPluginReturnPromise),
    ]

    @objc func saved(_ call: CAPPluginCall) {
        call.resolve(Saved.address.map { ["address": $0] } ?? [:])
    }

    /// Check that a Winnowbox answers at the address, then save it and open it.
    @objc func open(_ call: CAPPluginCall) {
        guard let origin = Address.origin(call.getString("address")) else {
            call.reject("Enter an https address. Plain http only works for localhost.")
            return
        }
        Task { @MainActor in
            guard await Self.answers(origin) else {
                call.reject("No Winnowbox answered at \(origin). Check the address and your connection.")
                return
            }
            // The owner left the app while the check ran: change nothing.
            guard let window = bridge?.viewController?.view.window,
                  window.windowScene?.activationState == .foregroundActive else {
                call.reject("Cancelled.")
                return
            }
            if let before = Saved.address, before != origin {
                // A different server: nothing from the old one comes along.
                await WKWebsiteDataStore.default().removeData(
                    ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast)
            }
            Saved.address = origin
            call.resolve()
            window.rootViewController = WebViewController(origin: origin)
        }
    }

    private static func answers(_ origin: String) async -> Bool {
        guard let url = URL(string: origin + "/api/health") else { return false }
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 30 // a sleeping server takes a while to wake
        configuration.timeoutIntervalForResource = 45
        let session = URLSession(configuration: configuration, delegate: NoRedirects(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        guard let (body, response) = try? await session.data(from: url),
              (response as? HTTPURLResponse)?.statusCode == 200 else { return false }
        return String(decoding: body.prefix(4096), as: UTF8.self)
            .replacingOccurrences(of: " ", with: "")
            .contains("\"ok\":true")
    }
}

private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? {
        nil
    }
}

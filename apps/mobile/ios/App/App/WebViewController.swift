import UIKit
import WebKit

/// Your Winnowbox, in a plain WKWebView: no Capacitor bridge and no script message handler, so the page has
/// exactly the powers it has in a browser. Only the saved origin loads here; other links go to Safari.
class WebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate {
    private let origin: String
    private var web: WKWebView!
    private let problem = UIStackView()

    init(origin: String) {
        self.origin = origin
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) {
        fatalError("Not used from a storyboard")
    }

    override var preferredStatusBarStyle: UIStatusBarStyle { .lightContent }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .winnowbox

        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default() // on disk, so sign-in survives closing the app
        web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        web.isOpaque = false
        web.backgroundColor = .winnowbox
        web.scrollView.backgroundColor = .winnowbox
        web.scrollView.contentInsetAdjustmentBehavior = .never
        #if DEBUG
        if #available(iOS 16.4, *) { web.isInspectable = true }
        #endif
        buildProblemView()

        // Keep the page clear of the status bar, notch or island, home indicator and keyboard.
        for child in [web!, problem] as [UIView] {
            child.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(child)
            NSLayoutConstraint.activate([
                child.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
                child.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
                child.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
                child.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            ])
        }
        load()
    }

    private func load() {
        problem.isHidden = true
        web.isHidden = false
        if let url = URL(string: origin + "/") { web.load(URLRequest(url: url)) }
    }

    private func buildProblemView() {
        problem.axis = .vertical
        problem.alignment = .center
        problem.spacing = 16
        problem.isHidden = true
        problem.isLayoutMarginsRelativeArrangement = true
        problem.layoutMargins = UIEdgeInsets(top: 32, left: 32, bottom: 32, right: 32)
        let text = UILabel()
        text.text = "Can’t reach \(origin)"
        text.textColor = .white
        text.numberOfLines = 0
        text.textAlignment = .center
        let retry = UIButton(configuration: .filled(), primaryAction: UIAction(title: "Try again") { [weak self] _ in
            self?.load()
        })
        let change = UIButton(configuration: .plain(), primaryAction: UIAction(title: "Change address") { [weak self] _ in
            self?.view.window?.rootViewController = SetupViewController()
        })
        let above = UIView(), below = UIView()
        for item in [above, text, retry, change, below] { problem.addArrangedSubview(item) }
        above.heightAnchor.constraint(equalTo: below.heightAnchor).isActive = true
    }

    private func tell(_ message: String) {
        guard presentedViewController == nil else { return }
        let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        present(alert, animated: true)
    }

    private func openOutside(_ url: URL) {
        if url.host?.lowercased() == "accounts.google.com" {
            // Google refuses embedded views, and a sign-in finished in Safari would not sign the app in.
            tell("Google sign-in doesn’t work in the app yet. Use your email and password.")
            return
        }
        guard ["https", "http", "mailto", "tel"].contains(url.scheme?.lowercased() ?? "") else { return }
        UIApplication.shared.open(url) { [weak self] opened in
            if !opened { self?.tell("No app on this device opens that link.") }
        }
    }

    // MARK: Where the web view may go

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        let inFrame = action.targetFrame.map { !$0.isMainFrame } ?? false
        if inFrame, url?.scheme == "about" {
            decisionHandler(.allow)
        } else if let url, !Address.sameOrigin(origin, url) {
            decisionHandler(.cancel)
            if !inFrame { openOutside(url) }
        } else if action.shouldPerformDownload {
            decisionHandler(.cancel)
            tell("Downloads don’t work in the app yet. Open your Winnowbox in Safari to save the file.")
        } else {
            decisionHandler(.allow)
        }
    }

    /// Links that ask for a new window (target="_blank").
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if Address.sameOrigin(origin, url) { webView.load(action.request) } else { openOutside(url) }
        }
        return nil
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor securityOrigin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed(error)
    }

    private func failed(_ error: Error) {
        let error = error as NSError
        // Cancelled by the policy above or by a newer navigation: the page on screen is fine.
        if error.domain == NSURLErrorDomain && error.code == NSURLErrorCancelled { return }
        if error.domain == "WebKitErrorDomain" && error.code == 102 { return }
        web.isHidden = true
        problem.isHidden = false
    }

    /// iOS may end the page's process while the app is in the background.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        load()
    }
}

import UIKit

/// One window: your Winnowbox once an address is saved, else the setup screen.
class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: windowScene)
        window.backgroundColor = .winnowbox
        self.window = window
        if options.shortcutItem == nil, let origin = Saved.address {
            window.rootViewController = WebViewController(origin: origin)
        } else {
            window.rootViewController = SetupViewController()
        }
        window.makeKeyAndVisible()
    }

    /// "Change address", from pressing and holding the app icon.
    func windowScene(
        _ windowScene: UIWindowScene,
        performActionFor shortcutItem: UIApplicationShortcutItem,
        completionHandler: @escaping (Bool) -> Void
    ) {
        if !(window?.rootViewController is SetupViewController) {
            window?.rootViewController = SetupViewController()
        }
        completionHandler(true)
    }
}

extension UIColor {
    /// The web app's background, #0a0c10.
    static let winnowbox = UIColor(red: 10 / 255, green: 12 / 255, blue: 16 / 255, alpha: 1)
}

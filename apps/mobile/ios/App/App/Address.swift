import Foundation

/// A Winnowbox address is an origin. https anywhere; plain http only for this device (which, in the Simulator,
/// is the Mac). Keep in step with Android's Address.java. Info.plist allows plain http for the same two hosts.
enum Address {
    private static let plainHTTPHosts = ["localhost", "127.0.0.1"]

    /// The origin (scheme://host[:port]) of what was typed, or nil when it may not be used.
    static func origin(_ typed: String?) -> String? {
        var text = (typed ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return nil }
        if !text.contains("://") { text = "https://" + text }
        // Only the scheme, host and port matter; the rest may hold characters URL parsers disagree about.
        guard !text.contains("\\"), let separator = text.range(of: "://") else { return nil }
        let scheme = text[..<separator.lowerBound].lowercased()
        let rest = text[separator.upperBound...]
        let authority = rest.prefix { !"/?#".contains($0) }.lowercased()
        // A plain host name, IPv4 address or bracketed IPv6 address, and maybe a port. No user name, no escapes.
        let pattern = #"^(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(:[0-9]{1,5})?$"#
        guard authority.range(of: pattern, options: .regularExpression) != nil else { return nil }
        var host = authority
        var port: Int?
        if !authority.hasSuffix("]"), let colon = authority.lastIndex(of: ":") {
            host = String(authority[..<colon])
            port = Int(authority[authority.index(after: colon)...])
            guard let number = port, number <= 65535 else { return nil }
        }
        let https = scheme == "https"
        guard https || (scheme == "http" && plainHTTPHosts.contains(host)) else { return nil }
        guard let port, port != (https ? 443 : 80) else { return "\(scheme)://\(host)" }
        return "\(scheme)://\(host):\(port)"
    }

    /// True when the URL belongs to the saved origin.
    static func sameOrigin(_ saved: String?, _ url: URL?) -> Bool {
        guard let saved, let url else { return false }
        return saved == origin(url.absoluteString)
    }
}

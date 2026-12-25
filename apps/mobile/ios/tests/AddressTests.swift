// The address rules, run on the Mac itself (no Simulator):
//   swiftc App/App/Address.swift tests/AddressTests.swift -o /tmp/address-tests && /tmp/address-tests
import Foundation

func expect(_ condition: Bool, _ what: String) {
    if !condition {
        print("FAILED: \(what)")
        exit(1)
    }
}

@main
enum AddressTests {
    static func main() {
        let accepted = [
            " Mail.Example.com/inbox?x=1 ": "https://mail.example.com",
            "https://mail.example.com:8443/": "https://mail.example.com:8443",
            "http://127.0.0.1:8000": "http://127.0.0.1:8000",
            "http://localhost:80/": "http://localhost",
        ]
        for (typed, origin) in accepted {
            expect(Address.origin(typed) == origin, typed)
        }
        for typed in ["http://mail.example.com", "http://10.0.2.2:8000", "https://user:pw@mail.example.com",
                      "javascript://mail.example.com", "file:///etc/passwd", "https://mail.example.com:70000",
                      "https://mail%2eexample.com", ""] {
            expect(Address.origin(typed) == nil, typed)
        }

        let saved = "https://mail.example.com"
        expect(Address.sameOrigin(saved, URL(string: "https://mail.example.com/runs?a=b#d")), "same origin")
        for url in ["http://mail.example.com/", "https://mail.example.com.evil.test/",
                    "https://mail.example.com@evil.test/", "https://mail.example.com:8443/", "about:blank"] {
            expect(!Address.sameOrigin(saved, URL(string: url)), url)
        }
        print("Address rules: ok")
    }
}

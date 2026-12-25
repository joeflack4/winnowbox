//! The one thing the app stores: the address of the owner's Winnowbox.

use std::{fs, path::Path};
use url::{Host, Url};

/// What was typed, reduced to an origin (`https://host[:port]/`). Plain http is for this computer only.
pub fn parse(typed: &str) -> Result<Url, String> {
    let typed = typed.trim();
    if typed.is_empty() {
        return Err("Enter your Winnowbox address.".into());
    }
    let full = if typed.contains("://") {
        typed.to_string()
    } else {
        format!("https://{typed}")
    };
    let url = Url::parse(&full).map_err(|_| "That isn't a web address.".to_string())?;
    if !url.username().is_empty() || url.password().is_some() {
        return Err("Leave the user name and password out of the address.".into());
    }
    let Some(host) = url.host() else {
        return Err("That isn't a web address.".into());
    };
    let this_computer = match host {
        Host::Domain(name) => name == "localhost",
        Host::Ipv4(ip) => ip.octets() == [127, 0, 0, 1],
        Host::Ipv6(_) => false,
    };
    match url.scheme() {
        "https" => {}
        "http" if this_computer => {}
        _ => return Err("The address must start with https://.".into()),
    }
    Url::parse(&url.origin().ascii_serialization()).map_err(|_| "That isn't a web address.".into())
}

pub fn same_origin(a: &Url, b: &Url) -> bool {
    a.origin() == b.origin()
}

pub fn load(file: &Path) -> Option<Url> {
    parse(&fs::read_to_string(file).ok()?).ok()
}

pub fn store(file: &Path, address: &Url) -> std::io::Result<()> {
    if let Some(dir) = file.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::write(file, address.as_str())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn https_anywhere_and_http_only_on_this_computer() {
        assert_eq!(
            parse(" mail.example.com/inbox?a=1 ").unwrap().as_str(),
            "https://mail.example.com/"
        );
        assert_eq!(
            parse("http://127.0.0.1:8000/x").unwrap().as_str(),
            "http://127.0.0.1:8000/"
        );
        assert!(parse("http://localhost:8000").is_ok());
        for bad in [
            "",
            "http://example.com",
            "http://127.0.0.2",
            "http://localhost.example.com",
            "file:///etc/passwd",
            "javascript://x",
            "https://user:pw@example.com",
        ] {
            assert!(parse(bad).is_err(), "{bad} was accepted");
        }
    }

    #[test]
    fn navigation_stays_on_the_saved_origin() {
        let saved = parse("https://mail.example.com").unwrap();
        let url = |s: &str| Url::parse(s).unwrap();
        assert!(same_origin(&saved, &url("https://mail.example.com/login")));
        for other in [
            "http://mail.example.com",
            "https://mail.example.com:444",
            "https://mail.example.com.evil.test",
            "https://accounts.google.com",
        ] {
            assert!(
                !same_origin(&saved, &url(other)),
                "{other} counted as the same origin"
            );
        }
    }
}

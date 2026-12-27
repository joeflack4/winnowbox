# Winnowbox desktop app

A window around your own Winnowbox. It asks for its address once, then shows the same web app. It holds no mail
and no secrets: you sign in as you do in a browser. It is a [Tauri 2](https://tauri.app) project, built for the Mac
so far; Windows comes from the same project.

## Install

Download the `.dmg` from the newest `desktop-v*` [release](https://github.com/joeflack4/winnowbox/releases), open it
and drag Winnowbox to Applications. It runs on Apple silicon and Intel, macOS 11 or later.

The build isn't signed with an Apple developer certificate
([#81](https://github.com/joeflack4/winnowbox/issues/81)), so macOS blocks it the first time:

1. Open Winnowbox. macOS says it can't check it. Close that message.
2. Go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway** next to Winnowbox.

Or, in Terminal, remove the download mark:

```bash
xattr -dr com.apple.quarantine /Applications/Winnowbox.app
```

## Use

- On first run, enter your address. It must be `https://`; `http://` works only for `localhost` and `127.0.0.1`.
- **Winnowbox → Change Winnowbox Address…** (⌘,) changes it. ⌘R reloads; ⌘+, ⌘- and ⌘0 zoom.
- Links to other sites open in your default browser.
- Closing the window leaves the app in the Dock; ⌘Q quits.
- Sign in with your email and password. "Sign in with Google" doesn't work inside the app.

## Run and build

You need Node 22, Rust ([rustup](https://rustup.rs)) and Xcode's command line tools.

```bash
cd apps/desktop
npm ci
npm run dev      # run it
npm test         # the address rules
npm run build    # Winnowbox.app and .dmg, under src-tauri/target/release/bundle/
```

If `build` fails in `xattr`, another `xattr` comes before the system's on your `PATH`: run it as
`PATH=/usr/bin:$PATH npm run build`.

To try it against made-up mail, start the demo server from the repository root (see the main README) and enter
`http://127.0.0.1:8000`.

The "Desktop app" workflow builds the universal `.dmg` when run by hand (as an artifact) and on a `desktop-v*` tag
(on that tag's release). Set the version in `src-tauri/tauri.conf.json` before tagging.

## What it keeps, and what the page can do

The app writes your address and the window's size and position to
`~/Library/Application Support/app.winnowbox.desktop/`. The web view keeps what a browser would: the sign-in cookie
and page cache.

The window showing Winnowbox gets no Tauri commands and can only load your address's origin. Only the bundled
address screen can save an address (`src-tauri/capabilities/setup.json`).

## Microsoft Store package

`store/package.ps1` packs the built `Winnowbox.exe` as an `.msix`, and the "Desktop app" workflow installs, opens and
removes it on every run. The Store signs an `.msix` itself, so this route needs no paid certificate; an `.exe` or `.msi`
sent to the Store would. Windows won't install the unsigned `.msix` by hand: it is only for uploading to Partner Center.

The package needs the app's identity from Partner Center (**Product management → View app identity details**), as three
repository secrets: `WINDOWS_STORE_NAME`, `WINDOWS_STORE_PUBLISHER` and `WINDOWS_STORE_PUBLISHER_DISPLAY_NAME`. Without
them it gets a test identity. They aren't credentials: the package holds them, anyone can download it from the run for
3 days, and the Store shows them once the app is listed. The Store refuses a version that starts with 0, so app version 0.1.0 is package 1.1.0.0.

# Winnowbox for phones

A thin shell around your own Winnowbox. It asks for its address once, then shows the same web app full screen.
It holds no mail and no secrets: the only thing it stores is the address (plus the web app's own sign-in cookie,
as any browser would). Android is here now; iOS will come from this same Capacitor project.

## Get the app

In GitHub, open **Actions → Mobile app → Run workflow** (or push a tag such as `mobile-v0.1.0`). Download the
`winnowbox-android-debug-apk` artifact and unzip it.

To side-load it, either:

- copy `app-debug.apk` to the phone, open it, and allow installs from that app when Android asks; or
- with USB debugging on: `adb install -r app-debug.apk`.

It is a debug-signed build (no store account or signing key yet). Each CI run signs with a new debug key, so to update a
phone, uninstall the old app first. Needs Android 8 or newer.

## Use it

- Type your Winnowbox's address. It must be `https`. Plain `http` is accepted only for `localhost`, `127.0.0.1`
  and `10.0.2.2`.
- To change the address, press and hold the app icon and choose **Change address**.
- Back closes a menu, dialog or open email first, then goes back a page, then leaves the app.
- Links to other sites open in your browser.
- Sign in with your email and password. Google sign-in does not work inside the app yet.

## Build it yourself

Needs Node 24, Java 21 and the Android SDK (`platforms;android-37.0`, `build-tools;36.0.0`), with `ANDROID_HOME`
set.

```bash
cd apps/mobile
npm ci
npm run build:android
```

To inspect the app's pages with `chrome://inspect`, build with `(cd android && ./gradlew assembleDebug -Pinspect)`.

The APK is `android/app/build/outputs/apk/debug/app-debug.apk`. The address rules have unit tests:
`(cd android && ./gradlew testDebugUnitTest)`.

## Try it in an emulator with demo mode

Start the demo from the repository root (see the main README), on port 8000:

```bash
E2E_PASSWORD="choose-a-long-password" E2E_PORT=8000 .venv/bin/python e2e/serve.py
```

Then, with an emulator running:

```bash
adb reverse tcp:8000 tcp:8000
adb install -r apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk
```

In the app, enter `http://127.0.0.1:8000`. (`10.0.2.2` reaches your computer too, but the demo server refuses
sign-in from any address other than the one it was started with.)

## How it is put together

| Part | What it does |
|---|---|
| `www/` | The setup screen (bundled), and `back.js`, which the Back button runs in the web app |
| `android/.../MainActivity`, `ShellPlugin` | The setup screen and its two calls: the saved address, and check-and-open |
| `android/.../WebActivity` | Your Winnowbox in a plain WebView with **no** Capacitor bridge, limited to the saved origin |
| `android/.../Address` | Which addresses are allowed |

The web app is loaded from your own address, so its cookies and CSRF checks work as in a browser. If its markup
for rows or menus changes, `e2e/tests/mobile-back.spec.ts` fails.

For iOS: add the `ios` platform, implement the same `Shell` plugin and a `WKWebView` controller, and add an `ios`
job to `.github/workflows/mobile.yml`.

//! A window around the owner's own Winnowbox. It holds no mail and no secrets; sign-in is the web app's.
//!
//! Two windows: `setup` shows the bundled address screen and may call the two commands below; `main` shows the
//! web app from the saved address and may call nothing.

mod address;
#[cfg(windows)]
mod keys;
mod menu;

use std::{path::PathBuf, sync::Mutex, time::Duration};
use tauri::{
    webview::NewWindowResponse, AppHandle, Manager, State, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, Wry,
};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;
use url::Url;

const MAIN: &str = "main";
const SETUP: &str = "setup";

struct Shell {
    address: Mutex<Option<Url>>,
    zoom: Mutex<f64>,
}

impl Shell {
    fn address(&self) -> Option<Url> {
        self.address.lock().unwrap().clone()
    }
}

fn address_file(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    Ok(dir.join("address.txt"))
}

/// Whether a Winnowbox answers there. Redirects are not followed: the saved address must be the real one.
async fn answers(address: &Url) -> Result<(), String> {
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(30))
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .map_err(|e| e.to_string())?;
    let health = address.join("api/health").map_err(|e| e.to_string())?;
    let reply = client.get(health.as_str()).send().await.map_err(|_| {
        "Nothing answered at that address. Check it, and your connection.".to_string()
    })?;
    let ok = reply.status().is_success()
        && reply
            .text()
            .await
            .ok()
            .and_then(|body| serde_json::from_str::<serde_json::Value>(&body).ok())
            .is_some_and(|json| json["ok"] == true);
    if ok {
        Ok(())
    } else {
        Err("Something answered, but it isn't a working Winnowbox.".into())
    }
}

fn open_outside(app: &AppHandle, url: &Url) {
    if matches!(url.scheme(), "http" | "https" | "mailto") {
        let _ = app.opener().open_url(url.as_str(), None::<&str>);
    }
}

/// What the main window may load: the saved origin only. Other web links go to the default browser.
fn may_navigate(app: &AppHandle, url: &Url) -> bool {
    if matches!(url.as_str(), "about:blank" | "about:srcdoc") {
        return true;
    }
    if app
        .state::<Shell>()
        .address()
        .is_some_and(|a| address::same_origin(&a, url))
    {
        return true;
    }
    if url.host_str() == Some("accounts.google.com") {
        // Google refuses sign-in inside an app's web view, and a browser could not hand the session back.
        app.dialog()
            .message(
                "Signing in with Google doesn't work in the app yet. Use your email and password.",
            )
            .title("Winnowbox")
            .show(|_| {});
    } else {
        open_outside(app, url);
    }
    false
}

fn show(window: &WebviewWindow) {
    let _ = window.show();
    let _ = window.unminimize();
    let _ = window.set_focus();
}

fn show_main(app: &AppHandle, address: Url) -> tauri::Result<()> {
    if let Some(window) = app.get_webview_window(MAIN) {
        window.navigate(address)?;
        show(&window);
        return Ok(());
    }
    let navigation = app.clone();
    let popup = app.clone();
    let builder = WebviewWindowBuilder::new(app, MAIN, WebviewUrl::External(address))
        .title("Winnowbox")
        .inner_size(1200.0, 800.0)
        .min_inner_size(380.0, 480.0)
        .disable_drag_drop_handler()
        // WebView2 would otherwise remember what is typed into forms. Windows only; nothing to do elsewhere.
        .general_autofill_enabled(false)
        .on_navigation(move |url| may_navigate(&navigation, url))
        // Links that ask for a new window never get one: they open in the default browser.
        .on_new_window(move |url, _| {
            open_outside(&popup, &url);
            NewWindowResponse::Deny
        });
    // Outside the Mac a menu bar is part of a window: only this one gets it, not the address screen.
    #[cfg(not(target_os = "macos"))]
    let builder = builder.menu(menu::build(app)?);
    let window = builder.build()?;
    #[cfg(windows)]
    keys::forward(&window)?;
    show(&window);
    Ok(())
}

fn show_setup(app: &AppHandle) -> tauri::Result<()> {
    if let Some(window) = app.get_webview_window(SETUP) {
        show(&window);
        return Ok(());
    }
    WebviewWindowBuilder::new(app, SETUP, WebviewUrl::App("index.html".into()))
        .title("Winnowbox Address")
        .inner_size(460.0, 300.0)
        .resizable(false)
        .center()
        .general_autofill_enabled(false)
        .on_navigation(|url| url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost"))
        .build()?;
    Ok(())
}

/// Brings back whichever window fits: the app, or the address screen when no address is saved.
#[cfg(any(target_os = "macos", windows))]
fn reopen(app: &AppHandle) {
    if let Some(window) = app
        .get_webview_window(SETUP)
        .or_else(|| app.get_webview_window(MAIN))
    {
        show(&window);
    } else if let Some(address) = app.state::<Shell>().address() {
        let _ = show_main(app, address);
    } else {
        let _ = show_setup(app);
    }
}

#[tauri::command]
fn saved_address(shell: State<'_, Shell>) -> Option<String> {
    shell
        .address()
        .map(|a| a.as_str().trim_end_matches('/').to_string())
}

#[tauri::command]
async fn save_address(app: AppHandle, typed: String) -> Result<(), String> {
    let address = address::parse(&typed)?;
    answers(&address).await?;
    address::store(&address_file(&app)?, &address)
        .map_err(|_| "Couldn't save the address.".to_string())?;
    *app.state::<Shell>().address.lock().unwrap() = Some(address.clone());
    show_main(&app, address).map_err(|e| e.to_string())?;
    if let Some(window) = app.get_webview_window(SETUP) {
        let _ = window.close();
    }
    Ok(())
}

fn on_menu(app: &AppHandle, id: &str) {
    let shell = app.state::<Shell>();
    let window = app.get_webview_window(MAIN);
    match id {
        // On Windows, a window built inside a menu event handler deadlocks, so build it from another thread.
        "address" if cfg!(windows) => {
            let app = app.clone();
            std::thread::spawn(move || {
                let _ = show_setup(&app);
            });
        }
        "address" => {
            let _ = show_setup(app);
        }
        // Loading again, not `reload()`: that does nothing after a first load that failed.
        "reload" => {
            if let (Some(window), Some(address)) = (window, shell.address()) {
                let current = window
                    .url()
                    .ok()
                    .filter(|u| address::same_origin(&address, u));
                let _ = window.navigate(current.unwrap_or(address));
            }
        }
        "zoom-in" | "zoom-out" | "zoom-reset" => {
            if let Some(window) = window {
                let mut zoom = shell.zoom.lock().unwrap();
                *zoom = match id {
                    "zoom-in" => (*zoom + 0.1).min(2.0),
                    "zoom-out" => (*zoom - 0.1).max(0.5),
                    _ => 1.0,
                };
                let _ = window.set_zoom(*zoom);
            }
        }
        _ => {}
    }
}

pub fn run() {
    let builder = tauri::Builder::<Wry>::default();
    // Starting it again from the Start menu brings the running window back. The Mac does this by itself.
    // This plugin has to be the first one.
    #[cfg(windows)]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, _, _| reopen(app)));
    #[cfg(target_os = "macos")]
    let builder = builder.menu(menu::build);
    builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(
            tauri_plugin_opener::Builder::new()
                .open_js_links_on_click(false)
                .build(),
        )
        .plugin(
            tauri_plugin_window_state::Builder::new()
                .with_denylist(&[SETUP])
                .build(),
        )
        .invoke_handler(tauri::generate_handler![saved_address, save_address])
        .on_menu_event(|app, event| on_menu(app, event.id().as_ref()))
        .setup(|app| {
            let handle = app.handle();
            let address = address_file(handle).ok().and_then(|f| address::load(&f));
            app.manage(Shell {
                address: Mutex::new(address.clone()),
                zoom: Mutex::new(1.0),
            });
            match address {
                Some(address) => {
                    show_main(handle, address.clone())?;
                    // A dead address would leave a blank window, so say so on the address screen.
                    let handle = handle.clone();
                    tauri::async_runtime::spawn(async move {
                        if answers(&address).await.is_err() {
                            let _ = show_setup(&handle);
                        }
                    });
                }
                None => show_setup(handle)?,
            }
            Ok(())
        })
        // As Mac apps do, closing the main window keeps the app in the Dock. Elsewhere it quits.
        .on_window_event(|window, event| {
            if cfg!(target_os = "macos") && window.label() == MAIN {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while starting Winnowbox")
        .run(|app, event| {
            #[cfg(target_os = "macos")]
            if let tauri::RunEvent::Reopen { .. } = event {
                reopen(app);
            }
            #[cfg(not(target_os = "macos"))]
            let _ = (app, event);
        });
}

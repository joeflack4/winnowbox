//! Windows only. While the web page has the keyboard, WebView2 keeps the key presses to itself and the menu's
//! shortcuts never fire, so the app's own ones are picked up from WebView2 and passed to the menu's handler.

use tauri::{AppHandle, Manager, WebviewWindow};
use webview2_com::{
    AcceleratorKeyPressedEventHandler,
    Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_KEY_EVENT_KIND, COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN,
    },
};

#[link(name = "user32")]
extern "system" {
    fn GetKeyState(key: i32) -> i16;
}

fn held(key: i32) -> bool {
    // SAFETY: takes any key code and only reads the keyboard's state.
    unsafe { GetKeyState(key) < 0 }
}

/// The menu item for Ctrl and this key. The same shortcuts as in menu.rs.
fn menu_id(key: u32) -> Option<&'static str> {
    Some(match key {
        0xBC => "address",           // ,
        0x52 => "reload",            // R
        0x30 | 0x60 => "zoom-reset", // 0
        0xBB | 0x6B => "zoom-in",    // = and the number pad's +
        0xBD | 0x6D => "zoom-out",   // -
        _ => return None,
    })
}

pub fn forward(window: &WebviewWindow) -> tauri::Result<()> {
    let app: AppHandle = window.app_handle().clone();
    window.with_webview(move |webview| {
        let handler = AcceleratorKeyPressedEventHandler::create(Box::new(move |_, args| {
            let Some(args) = args else { return Ok(()) };
            let mut kind = COREWEBVIEW2_KEY_EVENT_KIND::default();
            let mut key = 0;
            // SAFETY: the arguments are alive for the length of this call.
            unsafe {
                args.KeyEventKind(&mut kind)?;
                args.VirtualKey(&mut key)?;
            }
            // Ctrl without Alt: AltGr is Ctrl+Alt, and types characters.
            if kind != COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN || !held(0x11) || held(0x12) {
                return Ok(());
            }
            if let Some(id) = menu_id(key) {
                unsafe { args.SetHandled(true)? };
                // Not inside WebView2's own callback, where building a window would deadlock.
                let app = app.clone();
                std::thread::spawn(move || crate::on_menu(&app, id));
            }
            Ok(())
        }));
        let mut token = 0;
        // SAFETY: called on the main thread, which is where with_webview runs this.
        let added = unsafe {
            webview
                .controller()
                .add_AcceleratorKeyPressed(&handler, &mut token)
        };
        if let Err(error) = added {
            eprintln!("menu shortcuts won't work over the page: {error}");
        }
    })
}

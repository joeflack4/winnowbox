fn main() {
    // Naming the app's commands makes each one need a permission. Only capabilities/setup.json grants them.
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["saved_address", "save_address"]),
    ))
    .expect("failed to run tauri-build");
}

fn main() {
    println!("cargo:rerun-if-changed=icons/icon.ico");
    let manifest = tauri_build::AppManifest::new().commands(&[
        "get_system_info",
        "get_settings",
        "update_settings",
        "start_discovery",
        "get_discovery",
        "cancel_discovery",
        "select_discovery_files",
        "list_connection_profiles",
        "create_connection_profile",
        "update_connection_profile",
        "delete_connection_profile",
        "get_connection_credential_state",
        "set_connection_credential",
        "clear_connection_credential",
        "select_connection_sqlite_file",
    ]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest))
        .expect("failed to build QueryFlow Tauri metadata");
}

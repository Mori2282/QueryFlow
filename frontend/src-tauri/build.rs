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
        "start_connection_probe",
        "get_connection_probe",
        "cancel_connection_probe",
        "get_schema_catalog",
        "refresh_schema_catalog",
        "cancel_schema_catalog",
        "update_schema_scope",
        "get_read_status",
        "preview_read_check",
        "confirm_read_check",
        "get_read_check",
        "cancel_read_check",
    ]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest))
        .expect("failed to build QueryFlow Tauri metadata");
}

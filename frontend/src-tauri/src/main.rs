#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;

#[cfg(windows)]
mod file_picker;

#[cfg(windows)]
mod sidecar;

#[cfg(windows)]
mod window;

#[cfg(windows)]
use tauri::Manager;

fn main() -> tauri::Result<()> {
    let context = tauri::generate_context!();
    #[cfg(windows)]
    window::set_app_id(&context.config().identifier);

    let builder = tauri::Builder::default()
        .manage(backend::BackendSession::default())
        .invoke_handler(tauri::generate_handler![
            backend::get_system_info,
            backend::get_settings,
            backend::update_settings,
            backend::start_discovery,
            backend::get_discovery,
            backend::cancel_discovery,
            backend::select_discovery_files,
            backend::profiles::list_connection_profiles,
            backend::profiles::create_connection_profile,
            backend::profiles::update_connection_profile,
            backend::profiles::delete_connection_profile,
            backend::profiles::get_connection_credential_state,
            backend::profiles::set_connection_credential,
            backend::profiles::clear_connection_credential,
            backend::profiles::select_connection_sqlite_file,
            backend::profiles::start_connection_probe,
            backend::profiles::get_connection_probe,
            backend::profiles::cancel_connection_probe,
            backend::catalog::get_schema_catalog,
            backend::catalog::refresh_schema_catalog,
            backend::catalog::cancel_schema_catalog,
            backend::catalog::update_schema_scope,
            backend::read_check::get_read_status,
            backend::read_check::preview_read_check,
            backend::read_check::confirm_read_check,
            backend::read_check::get_read_check,
            backend::read_check::cancel_read_check,
        ]);
    #[cfg(windows)]
    let builder = builder
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(
            tauri_plugin_window_state::Builder::default()
                .with_state_flags(window::PERSISTED_STATE)
                .skip_initial_state("main")
                .build(),
        )
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window::restore(&window);
                if let Ok(handle) = window.hwnd() {
                    window::set_small_icon(handle.0);
                }
            }
            let data_dir = app.path().app_data_dir()?;
            #[cfg(debug_assertions)]
            let (source, data_dir) = (
                sidecar::Source::Development,
                development_data_dir(data_dir)?,
            );
            #[cfg(not(debug_assertions))]
            let source = sidecar::Source::Bundle(app.path().resolve(
                "queryflow-backend.exe",
                tauri::path::BaseDirectory::Resource,
            )?);
            let options = sidecar::StartupOptions {
                data_dir,
                app_version: app.package_info().version.to_string(),
            };
            let session = app.state::<backend::BackendSession>().inner().clone();
            let runtime = sidecar::Runtime::start(source, options, session)?;
            app.manage(runtime);
            Ok(())
        });

    builder.build(context)?.run(|app, event| {
        #[cfg(windows)]
        match event {
            tauri::RunEvent::WindowEvent {
                label,
                event: tauri::WindowEvent::CloseRequested { api, .. },
                ..
            } if label == "main" => {
                // Request app exit so shutting down does not depend on WebView destruction.
                api.prevent_close();
                app.exit(0);
            }
            tauri::RunEvent::Exit => app.state::<sidecar::Runtime>().shutdown(),
            _ => {}
        }
        #[cfg(not(windows))]
        let _ = (app, event);
    });
    Ok(())
}

#[cfg(all(windows, debug_assertions))]
fn development_data_dir(app_data_dir: std::path::PathBuf) -> std::io::Result<std::path::PathBuf> {
    let Some(profile) = std::env::var_os("QUERYFLOW_DEV_DATA_PROFILE") else {
        return Ok(app_data_dir);
    };
    let profile = profile
        .to_str()
        .filter(|value| {
            (1..=48).contains(&value.len())
                && value
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
        })
        .ok_or_else(|| std::io::Error::other("Invalid QueryFlow development data profile"))?;
    Ok(app_data_dir
        .join("dev-profiles")
        .join(format!("profile-{profile}")))
}

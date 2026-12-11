#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;

#[cfg(windows)]
mod sidecar;

#[cfg(windows)]
mod window;

#[cfg(windows)]
use tauri::Manager;

fn main() -> tauri::Result<()> {
    let builder = tauri::Builder::default()
        .manage(backend::BackendSession::default())
        .invoke_handler(tauri::generate_handler![
            backend::get_system_info,
            backend::get_settings,
            backend::update_settings,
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
            }
            let handle = app.handle().clone();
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
            let runtime = sidecar::Runtime::start(source, options, session, move || {
                let main_thread_handle = handle.clone();
                let _ = handle.run_on_main_thread(move || {
                    if let Some(window) = main_thread_handle.get_webview_window("main") {
                        let _ = window.set_title("QueryFlow — Backend unavailable");
                    }
                });
            })?;
            app.manage(runtime);
            Ok(())
        });

    builder
        .build(tauri::generate_context!())?
        .run(|app, event| {
            #[cfg(windows)]
            if matches!(event, tauri::RunEvent::Exit) {
                app.state::<sidecar::Runtime>().shutdown();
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

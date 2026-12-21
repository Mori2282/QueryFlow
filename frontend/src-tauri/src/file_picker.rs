use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;

use tauri::WebviewWindow;
use windows::Win32::Foundation::HWND;
use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_APARTMENTTHREADED, CoCreateInstance, CoInitializeEx,
    CoTaskMemFree, CoUninitialize,
};
use windows::Win32::UI::Shell::Common::COMDLG_FILTERSPEC;
use windows::Win32::UI::Shell::{
    FOS_DONTADDTORECENT, FOS_FILEMUSTEXIST, FOS_FORCEFILESYSTEM, FOS_NOCHANGEDIR,
    FOS_NODEREFERENCELINKS, FOS_PATHMUSTEXIST, FOS_PICKFOLDERS, FileOpenDialog, IFileOpenDialog,
    SIGDN_FILESYSPATH,
};
use windows::core::w;

static OPEN: AtomicBool = AtomicBool::new(false);

struct DialogPermit;

impl Drop for DialogPermit {
    fn drop(&mut self) {
        OPEN.store(false, Ordering::Release);
    }
}

struct ComApartment;

impl Drop for ComApartment {
    fn drop(&mut self) {
        // Successful initialization on this same thread is balanced here.
        unsafe { CoUninitialize() };
    }
}

#[derive(Debug)]
pub(crate) enum PickerError {
    Busy,
    Unavailable,
}

pub(crate) enum PickerMode {
    Discovery,
    Directory,
    Sqlite,
}

pub(crate) async fn choose(
    window: WebviewWindow,
    mode: PickerMode,
) -> Result<Option<String>, PickerError> {
    if OPEN.swap(true, Ordering::AcqRel) {
        return Err(PickerError::Busy);
    }
    let permit = DialogPermit;
    let owner = window.clone();
    let (sender, receiver) = mpsc::sync_channel(1);
    window
        .run_on_main_thread(move || {
            let _permit = permit;
            let result = owner
                .hwnd()
                .map_err(|_| PickerError::Unavailable)
                .and_then(|handle| {
                    choose_on_ui_thread(HWND(handle.0), mode).map_err(|_| PickerError::Unavailable)
                });
            let _ = sender.send(result);
        })
        .map_err(|_| PickerError::Unavailable)?;
    tauri::async_runtime::spawn_blocking(move || {
        receiver.recv().map_err(|_| PickerError::Unavailable)
    })
    .await
    .map_err(|_| PickerError::Unavailable)??
}

fn choose_on_ui_thread(owner: HWND, mode: PickerMode) -> windows::core::Result<Option<String>> {
    // The modal owns the main HWND. All COM objects are created and released on the UI thread.
    unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()?;
        let _apartment = ComApartment;
        let dialog: IFileOpenDialog =
            CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)?;
        let folder = matches!(mode, PickerMode::Directory);
        let options = FOS_FORCEFILESYSTEM
            | FOS_PATHMUSTEXIST
            | FOS_DONTADDTORECENT
            | FOS_NOCHANGEDIR
            | FOS_NODEREFERENCELINKS
            | if folder {
                FOS_PICKFOLDERS
            } else {
                FOS_FILEMUSTEXIST
            };
        dialog.SetOptions(options)?;
        if !folder {
            let filter = if matches!(mode, PickerMode::Sqlite) {
                COMDLG_FILTERSPEC {
                    pszName: w!("SQLite"),
                    pszSpec: w!("*.db;*.sqlite;*.sqlite3"),
                }
            } else {
                COMDLG_FILTERSPEC {
                    pszName: w!("SQLite, Excel, CSV"),
                    pszSpec: w!("*.db;*.sqlite;*.sqlite3;*.xlsx;*.xls;*.csv"),
                }
            };
            dialog.SetFileTypes(&[filter])?;
        }
        if let Err(error) = dialog.Show(Some(owner)) {
            if error.code().0 as u32 == 0x800704C7 {
                return Ok(None); // HRESULT_FROM_WIN32(ERROR_CANCELLED)
            }
            return Err(error);
        }
        let result = dialog.GetResult()?;
        let location = result.GetDisplayName(SIGDN_FILESYSPATH)?;
        let path = location.to_string();
        CoTaskMemFree(Some(location.0.cast()));
        Ok(Some(path?))
    }
}

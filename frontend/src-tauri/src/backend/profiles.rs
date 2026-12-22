use serde::de::DeserializeOwned;
use tauri::{State, ipc::InvokeBody, ipc::Request};
use uuid::Uuid;

use super::contracts::{
    ConnectionFileChoice, ConnectionProfile, CredentialInput, CredentialState, ProbeSnapshot,
    ProfileDeletion, ProfileInput, ProfileUpdate, ProfileVersion,
};
use super::{BackendClient, BackendSession, ErrorResponse, local_error};

const ROUTE: &str = "/api/v1/connection-profiles";
const LIST_LIMIT: u64 = 512 * 1024;

fn invalid_request() -> ErrorResponse {
    local_error(
        "validation_error",
        "The connection profile request is invalid.",
        false,
    )
}

pub(super) fn profile_id(value: &str) -> Result<Uuid, ErrorResponse> {
    Uuid::parse_str(value).map_err(|_| invalid_request())
}

pub(super) fn decode<T: DeserializeOwned>(body: &InvokeBody) -> Result<T, ErrorResponse> {
    match body {
        InvokeBody::Json(body) => T::deserialize(body),
        InvokeBody::Raw(body) => serde_json::from_slice(body),
    }
    .map_err(|_| invalid_request())
}

impl BackendClient {
    pub(super) fn list_profiles(&self) -> Result<Vec<ConnectionProfile>, ErrorResponse> {
        self.send_limited(self.http.get(format!("{}{ROUTE}", self.origin)), LIST_LIMIT)
    }

    pub(super) fn connection_probe(
        &self,
        id: Uuid,
    ) -> Result<Option<ProbeSnapshot>, ErrorResponse> {
        self.send(self.http.get(format!("{}{ROUTE}/{id}/probe", self.origin)))
    }
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Change<T> {
    value: T,
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct ProfileChange<T> {
    pub(super) id: String,
    pub(super) value: T,
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct CancelProbe {
    id: String,
    probe_id: String,
}

#[tauri::command]
pub(crate) async fn start_connection_probe(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ProbeSnapshot, ErrorResponse> {
    let change: ProfileChange<ProfileVersion> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .post(format!("{}{ROUTE}/{id}/probe", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn get_connection_probe(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<Option<ProbeSnapshot>, ErrorResponse> {
    let id = profile_id(&id)?;
    backend
        .execute(move |client| client.connection_probe(id))
        .await
}

#[tauri::command]
pub(crate) async fn cancel_connection_probe(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ProbeSnapshot, ErrorResponse> {
    let change: CancelProbe = decode(request.body())?;
    let id = profile_id(&change.id)?;
    let probe_id = profile_id(&change.probe_id)?;
    backend
        .execute(move |client| {
            client.send(client.http.post(format!(
                "{}{ROUTE}/{id}/probe/{probe_id}/cancel",
                client.origin
            )))
        })
        .await
}

#[tauri::command]
pub(crate) async fn list_connection_profiles(
    backend: State<'_, BackendSession>,
) -> Result<Vec<ConnectionProfile>, ErrorResponse> {
    backend.execute(|client| client.list_profiles()).await
}

#[tauri::command]
pub(crate) async fn create_connection_profile(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ConnectionProfile, ErrorResponse> {
    let change: Change<ProfileInput> = decode(request.body())?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .post(format!("{}{ROUTE}", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn update_connection_profile(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ConnectionProfile, ErrorResponse> {
    let change: ProfileChange<ProfileUpdate> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .put(format!("{}{ROUTE}/{id}", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn delete_connection_profile(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ProfileDeletion, ErrorResponse> {
    let change: ProfileChange<ProfileVersion> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .delete(format!("{}{ROUTE}/{id}", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn get_connection_credential_state(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<CredentialState, ErrorResponse> {
    let id = profile_id(&id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .get(format!("{}{ROUTE}/{id}/credential", client.origin)),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn set_connection_credential(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<CredentialState, ErrorResponse> {
    // Explicit parsing prevents serde error details from reflecting input into the WebView.
    let change: ProfileChange<CredentialInput> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .put(format!("{}{ROUTE}/{id}/credential", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn clear_connection_credential(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<CredentialState, ErrorResponse> {
    let change: ProfileChange<ProfileVersion> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .delete(format!("{}{ROUTE}/{id}/credential", client.origin))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn select_connection_sqlite_file(
    backend: State<'_, BackendSession>,
    window: tauri::WebviewWindow,
) -> Result<Option<ConnectionFileChoice>, ErrorResponse> {
    #[cfg(windows)]
    {
        use super::{contracts::ConnectionFileRequest, picker_error};
        use crate::file_picker::{PickerMode, choose};

        let Some(path) = choose(window, PickerMode::Sqlite)
            .await
            .map_err(picker_error)?
        else {
            return Ok(None);
        };
        backend
            .execute(move |client| {
                client.send(
                    client
                        .http
                        .post(format!("{}{ROUTE}/files", client.origin))
                        .json(&ConnectionFileRequest { path }),
                )
            })
            .await
            .map(Some)
    }
    #[cfg(not(windows))]
    {
        let _ = (backend, window);
        Err(local_error(
            "file_picker_unavailable",
            "The file dialog is unavailable.",
            false,
        ))
    }
}

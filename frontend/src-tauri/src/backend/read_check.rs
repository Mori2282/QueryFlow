use super::contracts::{ReadConsent, ReadJob, ReadPreview, ReadScope, ReadStatus};
use super::profiles::{ProfileChange, decode, profile_id};
use super::{BackendClient, BackendSession, ErrorResponse};
use tauri::{State, ipc::Request};
use uuid::Uuid;

impl BackendClient {
    fn read_route(&self, id: Uuid) -> String {
        format!("{}/api/v1/connection-profiles/{id}/read-check", self.origin)
    }
    pub(super) fn read_status(&self, id: Uuid) -> Result<ReadStatus, ErrorResponse> {
        self.send(self.http.get(self.read_route(id)))
    }
}

#[tauri::command]
pub(crate) async fn get_read_status(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<ReadStatus, ErrorResponse> {
    let id = profile_id(&id)?;
    backend.execute(move |client| client.read_status(id)).await
}

#[tauri::command]
pub(crate) async fn preview_read_check(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ReadPreview, ErrorResponse> {
    let change: ProfileChange<ReadScope> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .post(format!("{}/preview", client.read_route(id)))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn confirm_read_check(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<ReadJob, ErrorResponse> {
    let change: ProfileChange<ReadConsent> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .post(format!("{}/confirm", client.read_route(id)))
                    .json(&change.value),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn get_read_check(
    backend: State<'_, BackendSession>,
    id: String,
    job: String,
) -> Result<ReadJob, ErrorResponse> {
    let id = profile_id(&id)?;
    let job = profile_id(&job)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .get(format!("{}/jobs/{job}", client.read_route(id))),
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn cancel_read_check(
    backend: State<'_, BackendSession>,
    id: String,
    job: String,
) -> Result<ReadJob, ErrorResponse> {
    let id = profile_id(&id)?;
    let job = profile_id(&job)?;
    backend
        .execute(move |client| {
            client.send(
                client
                    .http
                    .post(format!("{}/jobs/{job}/cancel", client.read_route(id))),
            )
        })
        .await
}

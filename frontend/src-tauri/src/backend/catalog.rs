use tauri::{State, ipc::Request};
use uuid::Uuid;

use super::contracts::{CatalogRefresh, CatalogScopeUpdate, CatalogState};
use super::profiles::{ProfileChange, decode, profile_id};
use super::{BackendClient, BackendSession, ErrorResponse};

const CATALOG_RESPONSE: u64 = 1024 * 1024;

impl BackendClient {
    pub(super) fn catalog_route(&self, id: Uuid) -> String {
        format!("{}/api/v1/connection-profiles/{id}/catalog", self.origin)
    }

    pub(super) fn catalog(&self, id: Uuid) -> Result<Option<CatalogState>, ErrorResponse> {
        self.send_limited(self.http.get(self.catalog_route(id)), CATALOG_RESPONSE)
    }
}

#[tauri::command]
pub(crate) async fn get_schema_catalog(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<Option<CatalogState>, ErrorResponse> {
    let id = profile_id(&id)?;
    backend.execute(move |client| client.catalog(id)).await
}

#[tauri::command]
pub(crate) async fn refresh_schema_catalog(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<CatalogState, ErrorResponse> {
    let change: ProfileChange<CatalogRefresh> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send_limited(
                client
                    .http
                    .post(client.catalog_route(id))
                    .json(&change.value),
                CATALOG_RESPONSE,
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn cancel_schema_catalog(
    backend: State<'_, BackendSession>,
    id: String,
    operation: String,
) -> Result<CatalogState, ErrorResponse> {
    let id = profile_id(&id)?;
    let operation = profile_id(&operation)?;
    backend
        .execute(move |client| {
            client.send_limited(
                client
                    .http
                    .post(format!("{}/{operation}/cancel", client.catalog_route(id))),
                CATALOG_RESPONSE,
            )
        })
        .await
}

#[tauri::command]
pub(crate) async fn update_schema_scope(
    backend: State<'_, BackendSession>,
    request: Request<'_>,
) -> Result<CatalogState, ErrorResponse> {
    let change: ProfileChange<CatalogScopeUpdate> = decode(request.body())?;
    let id = profile_id(&change.id)?;
    backend
        .execute(move |client| {
            client.send_limited(
                client
                    .http
                    .put(format!("{}/scope", client.catalog_route(id)))
                    .json(&change.value),
                CATALOG_RESPONSE,
            )
        })
        .await
}

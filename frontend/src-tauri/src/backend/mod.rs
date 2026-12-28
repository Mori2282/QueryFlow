pub(crate) mod catalog;
mod contracts;
pub(crate) mod profiles;
pub(crate) mod read_check;

use std::io::{self, Read};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use reqwest::blocking::{Client, RequestBuilder};
use reqwest::redirect::Policy;
use serde::de::DeserializeOwned;
use tauri::State;
use uuid::Uuid;

use self::contracts::HealthResponse;
pub(crate) use self::contracts::{
    AppSettings, DiscoverySelection, DiscoverySnapshot, ErrorResponse, FilePickKind, FileSelection,
    SettingsPatch, SystemInfo,
};

const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const MAX_RESPONSE: u64 = 8192;
const MAX_DISCOVERY_RESPONSE: u64 = 96 * 1024;
const DISCOVERY_ROUTE: &str = "/api/v1/discovery/jobs";

#[derive(Clone)]
pub(crate) struct BackendClient {
    http: Client,
    origin: String,
    token: Arc<str>,
}

impl BackendClient {
    pub(crate) fn new(port: u16, token: &str) -> Result<Self, ErrorResponse> {
        let http = Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .http1_only()
            .timeout(REQUEST_TIMEOUT)
            .build()
            .map_err(network_error)?;
        Ok(Self {
            http,
            origin: format!("http://127.0.0.1:{port}"),
            token: Arc::from(token),
        })
    }

    pub(crate) fn health(&self, timeout: Duration) -> Result<(), ErrorResponse> {
        let health: HealthResponse = self.send(
            self.http
                .get(format!("{}/health", self.origin))
                .timeout(timeout),
        )?;
        if health.status == "ok" {
            Ok(())
        } else {
            Err(invalid_response())
        }
    }

    fn system_info(&self) -> Result<SystemInfo, ErrorResponse> {
        self.send(self.http.get(format!("{}/api/v1/system/info", self.origin)))
    }

    fn settings(&self) -> Result<AppSettings, ErrorResponse> {
        self.send(self.http.get(format!("{}/api/v1/settings", self.origin)))
    }

    fn update(&self, patch: &SettingsPatch) -> Result<AppSettings, ErrorResponse> {
        self.send(
            self.http
                .patch(format!("{}/api/v1/settings", self.origin))
                .json(patch),
        )
    }

    fn send<T: DeserializeOwned>(&self, request: RequestBuilder) -> Result<T, ErrorResponse> {
        self.send_limited(request, MAX_RESPONSE)
    }

    fn start_discovery(
        &self,
        selection: DiscoverySelection,
    ) -> Result<DiscoverySnapshot, ErrorResponse> {
        self.send_limited(
            self.http
                .post(format!("{}{DISCOVERY_ROUTE}", self.origin))
                .json(&selection),
            MAX_DISCOVERY_RESPONSE,
        )
    }

    fn discovery(&self, id: Uuid, cancel: bool) -> Result<DiscoverySnapshot, ErrorResponse> {
        let url = format!("{}{DISCOVERY_ROUTE}/{id}", self.origin);
        let request = if cancel {
            self.http.post(format!("{url}/cancel"))
        } else {
            self.http.get(url)
        };
        self.send_limited(request, MAX_DISCOVERY_RESPONSE)
    }

    fn start_files(&self, selection: FileSelection) -> Result<DiscoverySnapshot, ErrorResponse> {
        self.send_limited(
            self.http
                .post(format!("{}{DISCOVERY_ROUTE}/files", self.origin))
                .json(&selection),
            MAX_DISCOVERY_RESPONSE,
        )
    }

    fn send_limited<T: DeserializeOwned>(
        &self,
        request: RequestBuilder,
        limit: u64,
    ) -> Result<T, ErrorResponse> {
        let response = request
            .bearer_auth(&self.token)
            .send()
            .map_err(network_error)?;
        let success = response.status().is_success();
        let mut body = Vec::new();
        response
            .take(limit + 1)
            .read_to_end(&mut body)
            .map_err(read_error)?;
        if body.len() as u64 > limit {
            return Err(invalid_response());
        }
        if success {
            serde_json::from_slice(&body).map_err(|_| invalid_response())
        } else {
            Err(serde_json::from_slice(&body).unwrap_or_else(|_| invalid_response()))
        }
    }
}

fn network_error(error: reqwest::Error) -> ErrorResponse {
    if error.is_timeout() {
        local_error("backend_timeout", "The backend request timed out.", true)
    } else {
        unavailable()
    }
}

fn read_error(error: io::Error) -> ErrorResponse {
    if error.kind() == io::ErrorKind::TimedOut {
        return local_error("backend_timeout", "The backend request timed out.", true);
    }
    if let Some(source) = error
        .into_inner()
        .and_then(|source| source.downcast::<reqwest::Error>().ok())
    {
        return network_error(*source);
    }
    invalid_response()
}

fn local_error(code: &str, message: &str, retryable: bool) -> ErrorResponse {
    ErrorResponse {
        code: code.into(),
        message: message.into(),
        details: Vec::new(),
        request_id: Uuid::new_v4().to_string(),
        retryable,
    }
}

fn invalid_response() -> ErrorResponse {
    local_error(
        "invalid_backend_response",
        "The backend response was invalid.",
        false,
    )
}

fn unavailable() -> ErrorResponse {
    local_error(
        "backend_unavailable",
        "The local backend is unavailable.",
        true,
    )
}

#[cfg(windows)]
fn picker_error(error: crate::file_picker::PickerError) -> ErrorResponse {
    use crate::file_picker::PickerError;
    match error {
        PickerError::Busy => {
            local_error("file_picker_busy", "The file dialog is already open.", true)
        }
        PickerError::Unavailable => local_error(
            "file_picker_unavailable",
            "The file dialog is unavailable.",
            false,
        ),
    }
}

#[derive(Clone, Default)]
pub(crate) struct BackendSession {
    connection: Arc<Mutex<Connection>>,
    busy: Arc<AtomicBool>,
}

#[derive(Default)]
enum Connection {
    #[default]
    Disconnected,
    Ready(BackendClient),
    StartupFailure {
        code: &'static str,
        message: &'static str,
    },
}

impl BackendSession {
    pub(crate) fn set_client(&self, client: Option<BackendClient>) {
        *self
            .connection
            .lock()
            .unwrap_or_else(|error| error.into_inner()) =
            client.map_or(Connection::Disconnected, Connection::Ready);
    }

    pub(crate) fn set_startup_failure(&self, code: &'static str, message: &'static str) {
        *self
            .connection
            .lock()
            .unwrap_or_else(|error| error.into_inner()) =
            Connection::StartupFailure { code, message };
    }

    async fn execute<T: Send + 'static>(
        &self,
        operation: impl FnOnce(BackendClient) -> Result<T, ErrorResponse> + Send + 'static,
    ) -> Result<T, ErrorResponse> {
        if self.busy.swap(true, Ordering::AcqRel) {
            return Err(local_error(
                "backend_busy",
                "Another backend request is in progress.",
                true,
            ));
        }
        let permit = BusyPermit(Arc::clone(&self.busy));
        let session = Arc::clone(&self.connection);
        tauri::async_runtime::spawn_blocking(move || {
            let _permit = permit;
            let client = match &*session.lock().unwrap_or_else(|error| error.into_inner()) {
                Connection::Ready(client) => client.clone(),
                Connection::Disconnected => return Err(unavailable()),
                Connection::StartupFailure { code, message } => {
                    return Err(local_error(code, message, false));
                }
            };
            operation(client)
        })
        .await
        .map_err(|_| unavailable())?
    }
}

struct BusyPermit(Arc<AtomicBool>);

impl Drop for BusyPermit {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}

#[tauri::command]
pub(crate) async fn get_system_info(
    backend: State<'_, BackendSession>,
) -> Result<SystemInfo, ErrorResponse> {
    backend.execute(|client| client.system_info()).await
}

#[tauri::command]
pub(crate) async fn get_settings(
    backend: State<'_, BackendSession>,
) -> Result<AppSettings, ErrorResponse> {
    backend.execute(|client| client.settings()).await
}

#[tauri::command]
pub(crate) async fn update_settings(
    backend: State<'_, BackendSession>,
    patch: tauri::ipc::Request<'_>,
) -> Result<AppSettings, ErrorResponse> {
    // Validate the IPC payload explicitly to return the same typed error for malformed arguments.
    let update: SettingsUpdate = match patch.body() {
        tauri::ipc::InvokeBody::Json(body) => serde_json::from_value(body.clone()),
        tauri::ipc::InvokeBody::Raw(body) => serde_json::from_slice(body),
    }
    .map_err(|_| local_error("validation_error", "The settings update is invalid.", false))?;
    backend
        .execute(move |client| client.update(&update.patch))
        .await
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct SettingsUpdate {
    patch: SettingsPatch,
}

#[tauri::command]
pub(crate) async fn start_discovery(
    backend: State<'_, BackendSession>,
    request: tauri::ipc::Request<'_>,
) -> Result<DiscoverySnapshot, ErrorResponse> {
    let start: DiscoveryStart = match request.body() {
        tauri::ipc::InvokeBody::Json(body) => serde_json::from_value(body.clone()),
        tauri::ipc::InvokeBody::Raw(body) => serde_json::from_slice(body),
    }
    .map_err(|_| {
        local_error(
            "validation_error",
            "The discovery request is invalid.",
            false,
        )
    })?;
    if !start.selection.consent {
        return Err(local_error(
            "discovery_consent_required",
            "Local discovery requires explicit consent.",
            false,
        ));
    }
    backend
        .execute(move |client| client.start_discovery(start.selection))
        .await
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct DiscoveryStart {
    selection: DiscoverySelection,
}

fn discovery_id(id: &str) -> Result<Uuid, ErrorResponse> {
    Uuid::parse_str(id).map_err(|_| {
        local_error(
            "validation_error",
            "The discovery job ID is invalid.",
            false,
        )
    })
}

#[tauri::command]
pub(crate) async fn get_discovery(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<DiscoverySnapshot, ErrorResponse> {
    let id = discovery_id(&id)?;
    backend
        .execute(move |client| client.discovery(id, false))
        .await
}

#[tauri::command]
pub(crate) async fn cancel_discovery(
    backend: State<'_, BackendSession>,
    id: String,
) -> Result<DiscoverySnapshot, ErrorResponse> {
    let id = discovery_id(&id)?;
    backend
        .execute(move |client| client.discovery(id, true))
        .await
}

#[tauri::command]
pub(crate) async fn select_discovery_files(
    backend: State<'_, BackendSession>,
    window: tauri::WebviewWindow,
    kind: FilePickKind,
) -> Result<Option<DiscoverySnapshot>, ErrorResponse> {
    #[cfg(windows)]
    {
        use crate::file_picker::{PickerMode, choose};
        let mode = match kind {
            FilePickKind::File => PickerMode::Discovery,
            FilePickKind::Directory => PickerMode::Directory,
        };
        let selection = choose(window, mode).await.map_err(picker_error)?;
        let Some(path) = selection else {
            return Ok(None);
        };
        return backend
            .execute(move |client| client.start_files(FileSelection { kind, path }))
            .await
            .map(Some);
    }
    #[cfg(not(windows))]
    {
        let _ = (backend, window, kind);
        Err(local_error(
            "file_picker_unavailable",
            "The file dialog is unavailable.",
            false,
        ))
    }
}

#[cfg(test)]
mod tests;

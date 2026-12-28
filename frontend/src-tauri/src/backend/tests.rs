use super::*;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::thread;

fn server(status: &'static str, body: &str, delay: Duration) -> (u16, thread::JoinHandle<String>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let body = body.to_owned();
    let worker = thread::spawn(move || {
        let (mut socket, _) = listener.accept().unwrap();
        socket
            .set_read_timeout(Some(Duration::from_secs(2)))
            .unwrap();
        let mut reader = BufReader::new(&socket);
        let mut head = String::new();
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line).unwrap() == 0 || line == "\r\n" {
                break;
            }
            head.push_str(&line);
        }
        thread::sleep(delay);
        let _ = write!(
            socket,
            "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
        head
    });
    (port, worker)
}

#[test]
fn get_settings_is_authorized_and_decodes_contract() {
    let (port, worker) = server(
        "200 OK",
        r##"{"theme":"system","locale":"ru","onboarding_completed":false,"startup_effects":true,
             "appearance":{"accent":"#a58aff","opacity":86,"glass":60,"blur":14,
             "glow":50,"radius":18,"density":"comfortable","motion":"balanced","speed":100,
             "ambient":true,"spotlight":true,"parallax":true,"page_transitions":true}}"##,
        Duration::ZERO,
    );
    let result = BackendClient::new(port, "test-token")
        .unwrap()
        .settings()
        .unwrap();
    let value = serde_json::to_value(result).unwrap();
    assert_eq!(value["locale"], "ru");
    assert_eq!(value["appearance"]["accent"], "#a58aff");
    let request = worker.join().unwrap().to_ascii_lowercase();
    assert!(request.starts_with("get /api/v1/settings http/1.1"));
    assert!(request.contains("authorization: bearer test-token"));
    assert!(!request.contains("origin:"));
}

#[test]
fn discovery_request_checks_uuid_and_authorizes_fixed_cancel_route() {
    let invalid = discovery_id("../settings").unwrap_err();
    assert_eq!(invalid.code, "validation_error");
    let id = Uuid::new_v4();
    let (port, worker) = server(
        "404 Not Found",
        r#"{"code":"discovery_not_found","message":"Missing.","details":[],"request_id":"test","retryable":false}"#,
        Duration::ZERO,
    );
    let error = BackendClient::new(port, "test-token")
        .unwrap()
        .discovery(id, true)
        .unwrap_err();
    assert_eq!(error.code, "discovery_not_found");
    let request = worker.join().unwrap().to_ascii_lowercase();
    assert!(request.starts_with(&format!("post /api/v1/discovery/jobs/{id}/cancel http/1.1")));
    assert!(request.contains("authorization: bearer test-token"));
    assert!(!request.contains("origin:"));
}

#[test]
fn profile_list_is_typed_and_uses_a_fixed_authenticated_route() {
    let (port, worker) = server("200 OK", "[]", Duration::ZERO);
    let profiles = BackendClient::new(port, "test-token")
        .unwrap()
        .list_profiles()
        .unwrap();
    assert!(profiles.is_empty());
    let request = worker.join().unwrap().to_ascii_lowercase();
    assert!(request.starts_with("get /api/v1/connection-profiles http/1.1"));
    assert!(request.contains("authorization: bearer test-token"));
    assert!(!request.contains("origin:"));
}

#[test]
fn connection_probe_reads_a_nullable_snapshot_from_a_fixed_route() {
    let (port, worker) = server("200 OK", "null", Duration::ZERO);
    let id = Uuid::new_v4();
    let report = BackendClient::new(port, "test-token")
        .unwrap()
        .connection_probe(id)
        .unwrap();
    assert!(report.is_none());
    let request = worker.join().unwrap().to_ascii_lowercase();
    assert!(request.starts_with(&format!(
        "get /api/v1/connection-profiles/{id}/probe http/1.1"
    )));
    assert!(request.contains("authorization: bearer test-token"));
}

#[test]
fn read_check_is_narrow_and_authenticated() {
    let id = uuid::Uuid::new_v4();
    let (port, worker) = server(
        "200 OK",
        r#"{"catalog":null,"availability":"unavailable","valid_until":null,"scope_revision":null,"profile_revision":null}"#,
        Duration::ZERO,
    );
    let status = BackendClient::new(port, "test-token")
        .unwrap()
        .read_status(id)
        .unwrap();
    assert!(matches!(
        status.availability,
        contracts::ReadAvailability::Unavailable
    ));
    let headers = worker.join().unwrap().to_lowercase();
    assert!(headers.starts_with(&format!(
        "get /api/v1/connection-profiles/{id}/read-check http/1.1"
    )));
    assert!(headers.contains("authorization: bearer test-token"));
    let extra = serde_json::json!({"scope_revision":id.to_string(),"sql":"SELECT 1"});
    assert!(serde_json::from_value::<contracts::ReadScope>(extra).is_err());
    assert!(profiles::profile_id("../catalog").is_err());
}

#[test]
fn schema_catalog_uses_an_authorized_fixed_route() {
    let (port, worker) = server("200 OK", "null", Duration::ZERO);
    let id = Uuid::new_v4();
    assert!(
        BackendClient::new(port, "test-token")
            .unwrap()
            .catalog(id)
            .unwrap()
            .is_none()
    );
    let request = worker.join().unwrap().to_ascii_lowercase();
    assert!(request.starts_with(&format!(
        "get /api/v1/connection-profiles/{id}/catalog http/1.1"
    )));
    assert!(request.contains("authorization: bearer test-token"));
    assert!(!request.contains("origin:"));
}

#[test]
fn schema_catalog_transports_dependency_metadata() {
    let id = Uuid::new_v4();
    let response = serde_json::json!({
        "operation_id": Uuid::new_v4(), "status": "ready", "structure_changed": true,
        "snapshot": {
            "source_id": id, "profile_revision": 1, "dialect": "postgresql",
            "version": Uuid::new_v4(), "scope_revision": Uuid::new_v4(),
            "refreshed_at": "2026-01-01T00:00:00Z", "selection": [],
            "metadata": {
                "database": "fixture", "schemas": ["sales"], "schema_name": "sales",
                "partial": false, "relations": [{
                    "name": "orders", "kind": "table", "comment": null,
                    "dependency": "standalone", "primary_key": null,
                    "unique_keys": [], "foreign_keys": [], "indexes": [],
                    "columns": [{
                        "name": "total", "data_type": "integer", "nullable": false,
                        "comment": null, "origin": "computed"
                    }]
                }]
            }
        }
    });
    let (port, worker) = server("200 OK", &response.to_string(), Duration::ZERO);
    let catalog = BackendClient::new(port, "test-token")
        .unwrap()
        .catalog(id)
        .unwrap()
        .unwrap();
    worker.join().unwrap();
    let encoded = serde_json::to_value(catalog).unwrap();
    assert_eq!(
        encoded["snapshot"]["metadata"]["relations"],
        response["snapshot"]["metadata"]["relations"],
    );
}

#[test]
fn rejected_credential_payload_and_profile_id_do_not_echo_input() {
    let invalid = tauri::ipc::InvokeBody::Json(serde_json::json!({
        "revision": 1, "password": "discard-input", "storage": "discard-input",
    }));
    let result = profiles::decode::<contracts::CredentialInput>(&invalid);
    let Err(error) = result else {
        panic!("accepted invalid storage mode")
    };
    assert_eq!(error.code, "validation_error");
    assert!(
        !serde_json::to_string(&error)
            .unwrap()
            .contains("discard-input")
    );
    assert_eq!(
        profiles::profile_id("../settings").unwrap_err().code,
        "validation_error"
    );
}

#[test]
fn missing_listener_is_unavailable() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    drop(listener);
    let error = BackendClient::new(port, "test-token")
        .unwrap()
        .settings()
        .unwrap_err();
    assert_eq!(error.code, "backend_unavailable");
    assert!(error.retryable);
    assert!(Uuid::parse_str(&error.request_id).is_ok());
}

#[test]
fn a_stalled_response_has_a_timeout() {
    let (port, worker) = server("200 OK", r#"{"status":"ok"}"#, Duration::from_millis(220));
    let error = BackendClient::new(port, "test-token")
        .unwrap()
        .health(Duration::from_millis(60))
        .unwrap_err();
    assert_eq!(error.code, "backend_timeout");
    worker.join().unwrap();
}

#[test]
fn invalid_payload_is_not_returned_to_the_webview() {
    let (port, worker) = server("200 OK", "injected test value", Duration::ZERO);
    let error = BackendClient::new(port, "test-token")
        .unwrap()
        .settings()
        .unwrap_err();
    assert_eq!(error.code, "invalid_backend_response");
    assert!(!error.message.contains("injected test value"));
    worker.join().unwrap();
}

#[test]
fn server_authorization_error_retains_request_id() {
    let (port, worker) = server(
        "401 Unauthorized",
        r#"{"code":"unauthorized","message":"Unauthorized","details":[],"request_id":"request-1","retryable":false}"#,
        Duration::ZERO,
    );
    let error = BackendClient::new(port, "test-token")
        .unwrap()
        .settings()
        .unwrap_err();
    assert_eq!(error.code, "unauthorized");
    assert_eq!(error.request_id, "request-1");
    assert!(!error.retryable);
    worker.join().unwrap();
}

#[test]
fn ipc_session_rejects_unavailable_and_concurrent_operations() {
    let session = BackendSession::default();
    let result = tauri::async_runtime::block_on(session.execute(|client| client.settings()));
    assert_eq!(result.unwrap_err().code, "backend_unavailable");
    session.set_client(Some(BackendClient::new(1, "test-token").unwrap()));
    session.busy.store(true, Ordering::Release);
    let result = tauri::async_runtime::block_on(session.execute(|client| client.settings()));
    assert_eq!(result.unwrap_err().code, "backend_busy");
}

#[test]
fn ipc_session_reports_startup_failure_without_request_retry() {
    let session = BackendSession::default();
    session.set_startup_failure(
        "backend_startup_failed",
        "The local backend could not start.",
    );
    let error =
        tauri::async_runtime::block_on(session.execute(|client| client.system_info())).unwrap_err();
    assert_eq!(error.code, "backend_startup_failed");
    assert!(!error.retryable);
}

#[test]
fn ipc_update_validates_the_typed_patch() {
    let patch: SettingsUpdate = serde_json::from_str(r#"{"patch":{"theme":"dark"}}"#).unwrap();
    assert_eq!(
        serde_json::to_value(patch.patch).unwrap(),
        serde_json::json!({"theme":"dark"})
    );
    for invalid in [
        r#"{"patch":{"theme":null}}"#,
        r#"{"patch":{"locale":"invalid"}}"#,
        r#"{"patch":{"appearance":null}}"#,
        r#"{"patch":{"startup_effects":null}}"#,
        r##"{"patch":{"appearance":{"accent":"#ffcc11"}}}"##,
        r#"{"patch":{"arbitrary":1}}"#,
        r#"{}"#,
    ] {
        assert!(serde_json::from_str::<SettingsUpdate>(invalid).is_err());
    }
}

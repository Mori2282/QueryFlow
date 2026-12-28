// Generated from FastAPI OpenAPI. Run python -m app.export_contracts in backend/.

use serde::{Deserialize, Deserializer, Serialize};

fn present<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(deserializer).map(Some)
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct AppSettings {
    pub(crate) theme: Theme,
    pub(crate) locale: Locale,
    pub(crate) onboarding_completed: bool,
    pub(crate) appearance: Appearance,
    pub(crate) startup_effects: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Appearance {
    pub(crate) accent: String,
    pub(crate) opacity: i64,
    pub(crate) glass: i64,
    pub(crate) blur: i64,
    pub(crate) glow: i64,
    pub(crate) radius: i64,
    pub(crate) density: Density,
    pub(crate) motion: MotionMode,
    pub(crate) speed: i64,
    pub(crate) ambient: bool,
    pub(crate) spotlight: bool,
    pub(crate) parallax: bool,
    pub(crate) page_transitions: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Authentication {
    #[serde(rename = "password")]
    Password,
    #[serde(rename = "integrated")]
    Integrated,
    #[serde(rename = "none")]
    None,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CatalogRefresh {
    pub(crate) revision: i64,
    pub(crate) schema_name: Option<String>,
    pub(crate) consent: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CatalogScopeUpdate {
    pub(crate) version: String,
    pub(crate) scope_revision: String,
    pub(crate) selection: Vec<CatalogSelection>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CatalogSelection {
    pub(crate) relation: String,
    pub(crate) columns: Vec<String>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CatalogSnapshot {
    pub(crate) source_id: String,
    pub(crate) profile_revision: i64,
    pub(crate) dialect: ConnectionKind,
    pub(crate) version: String,
    pub(crate) scope_revision: String,
    pub(crate) refreshed_at: String,
    pub(crate) metadata: SchemaMetadata,
    pub(crate) selection: Vec<CatalogSelection>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CatalogState {
    pub(crate) operation_id: String,
    pub(crate) status: CatalogStatus,
    pub(crate) code: Option<ProbeCode>,
    pub(crate) snapshot: Option<CatalogSnapshot>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) structure_changed: Option<bool>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum CatalogStatus {
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "cancelling")]
    Cancelling,
    #[serde(rename = "ready")]
    Ready,
    #[serde(rename = "failed")]
    Failed,
    #[serde(rename = "stale")]
    Stale,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ColumnMetadata {
    pub(crate) name: String,
    pub(crate) data_type: String,
    pub(crate) nullable: bool,
    pub(crate) comment: Option<String>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) origin: Option<ColumnOrigin>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ColumnOrigin {
    #[serde(rename = "stored")]
    Stored,
    #[serde(rename = "computed")]
    Computed,
    #[serde(rename = "unknown")]
    Unknown,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Confidence {
    #[serde(rename = "low")]
    Low,
    #[serde(rename = "medium")]
    Medium,
    #[serde(rename = "high")]
    High,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ConnectionFileChoice {
    pub(crate) id: String,
    pub(crate) file_name: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ConnectionFileRequest {
    pub(crate) path: String,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ConnectionKind {
    #[serde(rename = "postgresql")]
    Postgresql,
    #[serde(rename = "sql_server")]
    SqlServer,
    #[serde(rename = "sqlite")]
    Sqlite,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ConnectionProfile {
    pub(crate) id: String,
    pub(crate) revision: i64,
    pub(crate) settings: ProfileSettings,
    pub(crate) file_name: Option<String>,
    pub(crate) state: ConnectionState,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ConnectionState {
    #[serde(rename = "unverified")]
    Unverified,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CredentialInput {
    pub(crate) revision: i64,
    pub(crate) password: String,
    pub(crate) storage: CredentialStorage,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct CredentialState {
    pub(crate) status: CredentialStatus,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum CredentialStatus {
    #[serde(rename = "not_required")]
    NotRequired,
    #[serde(rename = "missing")]
    Missing,
    #[serde(rename = "stored")]
    Stored,
    #[serde(rename = "session")]
    Session,
    #[serde(rename = "unavailable")]
    Unavailable,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum CredentialStorage {
    #[serde(rename = "windows")]
    Windows,
    #[serde(rename = "session")]
    Session,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Density {
    #[serde(rename = "compact")]
    Compact,
    #[serde(rename = "comfortable")]
    Comfortable,
    #[serde(rename = "spacious")]
    Spacious,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct DiscoveryMetadata {
    pub(crate) infobase_kind: Option<String>,
    pub(crate) driver_major: Option<i64>,
    pub(crate) compatible_driver: Option<bool>,
    pub(crate) file_name: Option<String>,
    pub(crate) format_verified: Option<bool>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum DiscoveryMethod {
    #[serde(rename = "processes")]
    Processes,
    #[serde(rename = "services")]
    Services,
    #[serde(rename = "registry")]
    Registry,
    #[serde(rename = "configuration")]
    Configuration,
    #[serde(rename = "drivers")]
    Drivers,
    #[serde(rename = "listeners")]
    Listeners,
    #[serde(rename = "files")]
    Files,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum DiscoveryMode {
    #[serde(rename = "combined")]
    Combined,
    #[serde(rename = "quick")]
    Quick,
    #[serde(rename = "selective")]
    Selective,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct DiscoveryResult {
    pub(crate) id: String,
    pub(crate) source_type: SourceType,
    pub(crate) product_name: String,
    pub(crate) object_kind: ObjectKind,
    pub(crate) status: DiscoveryStatus,
    pub(crate) confidence: Confidence,
    pub(crate) methods: Vec<DiscoveryMethod>,
    pub(crate) requires_configuration: bool,
    pub(crate) detected_at: String,
    pub(crate) version: Option<String>,
    pub(crate) instance_name: Option<String>,
    pub(crate) host: Option<String>,
    pub(crate) port: Option<i64>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) metadata: Option<DiscoveryMetadata>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct DiscoverySelection {
    pub(crate) consent: bool,
    pub(crate) mode: DiscoveryMode,
    pub(crate) methods: Vec<DiscoveryMethod>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct DiscoverySnapshot {
    pub(crate) id: String,
    pub(crate) status: JobStatus,
    pub(crate) started_at: String,
    pub(crate) elapsed_ms: i64,
    pub(crate) methods: Vec<MethodProgress>,
    pub(crate) sources: Vec<DiscoveryResult>,
    pub(crate) found: i64,
    pub(crate) duplicates: i64,
    pub(crate) evidence_count: i64,
    pub(crate) unavailable_methods: i64,
    pub(crate) failed_methods: i64,
    pub(crate) limited: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum DiscoveryStatus {
    #[serde(rename = "installed")]
    Installed,
    #[serde(rename = "registered")]
    Registered,
    #[serde(rename = "detected")]
    Detected,
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "stopped")]
    Stopped,
    #[serde(rename = "client_detected")]
    ClientDetected,
    #[serde(rename = "listening")]
    Listening,
    #[serde(rename = "unsupported")]
    Unsupported,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ErrorDetail {
    pub(crate) field: String,
    pub(crate) message: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ErrorResponse {
    pub(crate) code: String,
    pub(crate) message: String,
    pub(crate) details: Vec<ErrorDetail>,
    pub(crate) request_id: String,
    pub(crate) retryable: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum FilePickKind {
    #[serde(rename = "file")]
    File,
    #[serde(rename = "directory")]
    Directory,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct FileSelection {
    pub(crate) kind: FilePickKind,
    pub(crate) path: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ForeignKeyMetadata {
    pub(crate) name: Option<String>,
    pub(crate) columns: Vec<String>,
    pub(crate) target: String,
    pub(crate) target_columns: Vec<String>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct HealthResponse {
    pub(crate) status: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct IndexMetadata {
    pub(crate) name: Option<String>,
    pub(crate) columns: Vec<String>,
    pub(crate) unique: bool,
    pub(crate) partial: bool,
    pub(crate) expression: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum JobStatus {
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "cancelling")]
    Cancelling,
    #[serde(rename = "completed")]
    Completed,
    #[serde(rename = "partial")]
    Partial,
    #[serde(rename = "failed")]
    Failed,
    #[serde(rename = "cancelled")]
    Cancelled,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct KeyMetadata {
    pub(crate) name: Option<String>,
    pub(crate) columns: Vec<String>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Locale {
    #[serde(rename = "ru")]
    Ru,
    #[serde(rename = "en")]
    En,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct MethodProgress {
    pub(crate) method: DiscoveryMethod,
    pub(crate) status: MethodStatus,
    pub(crate) elapsed_ms: i64,
    pub(crate) observations: i64,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum MethodStatus {
    #[serde(rename = "pending")]
    Pending,
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "completed")]
    Completed,
    #[serde(rename = "unavailable")]
    Unavailable,
    #[serde(rename = "failed")]
    Failed,
    #[serde(rename = "timed_out")]
    TimedOut,
    #[serde(rename = "cancelled")]
    Cancelled,
    #[serde(rename = "limited")]
    Limited,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum MotionMode {
    #[serde(rename = "static")]
    Static,
    #[serde(rename = "subtle")]
    Subtle,
    #[serde(rename = "balanced")]
    Balanced,
    #[serde(rename = "cinematic")]
    Cinematic,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ObjectKind {
    #[serde(rename = "instance")]
    Instance,
    #[serde(rename = "process")]
    Process,
    #[serde(rename = "client")]
    Client,
    #[serde(rename = "driver")]
    Driver,
    #[serde(rename = "platform")]
    Platform,
    #[serde(rename = "infobase")]
    Infobase,
    #[serde(rename = "listener")]
    Listener,
    #[serde(rename = "file")]
    File,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ProbeCode {
    #[serde(rename = "ok")]
    Ok,
    #[serde(rename = "cancelled")]
    Cancelled,
    #[serde(rename = "timeout")]
    Timeout,
    #[serde(rename = "driver_missing")]
    DriverMissing,
    #[serde(rename = "password_required")]
    PasswordRequired,
    #[serde(rename = "dns_failed")]
    DnsFailed,
    #[serde(rename = "server_unavailable")]
    ServerUnavailable,
    #[serde(rename = "auth_failed")]
    AuthFailed,
    #[serde(rename = "database_not_found")]
    DatabaseNotFound,
    #[serde(rename = "permission_denied")]
    PermissionDenied,
    #[serde(rename = "tls_error")]
    TlsError,
    #[serde(rename = "file_missing")]
    FileMissing,
    #[serde(rename = "file_changed")]
    FileChanged,
    #[serde(rename = "file_invalid")]
    FileInvalid,
    #[serde(rename = "file_unavailable")]
    FileUnavailable,
    #[serde(rename = "file_reselect")]
    FileReselect,
    #[serde(rename = "credential_store_unavailable")]
    CredentialStoreUnavailable,
    #[serde(rename = "incompatible")]
    Incompatible,
    #[serde(rename = "internal_error")]
    InternalError,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProbeResult {
    pub(crate) code: ProbeCode,
    pub(crate) elapsed_ms: i64,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProbeSnapshot {
    pub(crate) id: String,
    pub(crate) profile_revision: i64,
    pub(crate) status: ProbeStatus,
    pub(crate) result: Option<ProbeResult>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ProbeStatus {
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "cancelling")]
    Cancelling,
    #[serde(rename = "finished")]
    Finished,
    #[serde(rename = "stale")]
    Stale,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProfileDeletion {
    pub(crate) id: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProfileInput {
    pub(crate) settings: ProfileSettings,
    pub(crate) file_selection_id: Option<String>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProfileSettings {
    pub(crate) kind: ConnectionKind,
    pub(crate) name: String,
    pub(crate) timeout_seconds: i64,
    pub(crate) auth: Authentication,
    pub(crate) tls: TlsVerification,
    pub(crate) host: Option<String>,
    pub(crate) port: Option<i64>,
    pub(crate) instance: Option<String>,
    pub(crate) database: Option<String>,
    pub(crate) username: Option<String>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProfileUpdate {
    pub(crate) settings: ProfileSettings,
    pub(crate) file_selection_id: Option<String>,
    pub(crate) revision: i64,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ProfileVersion {
    pub(crate) revision: i64,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ReadAvailability {
    #[serde(rename = "unavailable")]
    Unavailable,
    #[serde(rename = "refresh")]
    Refresh,
    #[serde(rename = "select_key")]
    SelectKey,
    #[serde(rename = "ready")]
    Ready,
    #[serde(rename = "stale")]
    Stale,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadConsent {
    pub(crate) validation_id: String,
    pub(crate) query_version: String,
    pub(crate) canonical_version: String,
    pub(crate) consent: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadJob {
    pub(crate) id: String,
    pub(crate) outcome: ReadOutcome,
    pub(crate) value: Option<i64>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum ReadOutcome {
    #[serde(rename = "running")]
    Running,
    #[serde(rename = "value")]
    Value,
    #[serde(rename = "empty")]
    Empty,
    #[serde(rename = "failed")]
    Failed,
    #[serde(rename = "cancelled")]
    Cancelled,
    #[serde(rename = "timeout")]
    Timeout,
    #[serde(rename = "stale")]
    Stale,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadPreview {
    pub(crate) validation_id: String,
    pub(crate) query_version: String,
    pub(crate) canonical_version: String,
    pub(crate) canonical_sql: String,
    pub(crate) scope_revision: String,
    pub(crate) schema_name: String,
    pub(crate) relation: String,
    pub(crate) column: String,
    pub(crate) expires_in_seconds: i64,
    pub(crate) timeout_seconds: i64,
    pub(crate) result_bytes: i64,
    pub(crate) rows: i64,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadScope {
    pub(crate) scope_revision: String,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadStatus {
    pub(crate) catalog: Option<CatalogStatus>,
    pub(crate) availability: ReadAvailability,
    pub(crate) valid_until: Option<String>,
    pub(crate) scope_revision: Option<String>,
    pub(crate) profile_revision: Option<i64>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum RelationDependency {
    #[serde(rename = "standalone")]
    Standalone,
    #[serde(rename = "indirect")]
    Indirect,
    #[serde(rename = "unknown")]
    Unknown,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum RelationKind {
    #[serde(rename = "table")]
    Table,
    #[serde(rename = "view")]
    View,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct RelationMetadata {
    pub(crate) name: String,
    pub(crate) kind: RelationKind,
    pub(crate) comment: Option<String>,
    pub(crate) columns: Vec<ColumnMetadata>,
    pub(crate) primary_key: Option<KeyMetadata>,
    pub(crate) unique_keys: Vec<KeyMetadata>,
    pub(crate) foreign_keys: Vec<ForeignKeyMetadata>,
    pub(crate) indexes: Vec<IndexMetadata>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) dependency: Option<RelationDependency>,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct SchemaMetadata {
    pub(crate) database: String,
    pub(crate) schemas: Vec<String>,
    pub(crate) schema_name: Option<String>,
    pub(crate) relations: Vec<RelationMetadata>,
    pub(crate) partial: bool,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct SettingsPatch {
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) theme: Option<Theme>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) locale: Option<Locale>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) onboarding_completed: Option<bool>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) appearance: Option<Appearance>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub(crate) startup_effects: Option<bool>,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum SourceType {
    #[serde(rename = "postgresql")]
    Postgresql,
    #[serde(rename = "sql_server")]
    SqlServer,
    #[serde(rename = "ssms")]
    Ssms,
    #[serde(rename = "one_c")]
    OneC,
    #[serde(rename = "unknown")]
    Unknown,
    #[serde(rename = "sqlite")]
    Sqlite,
    #[serde(rename = "excel")]
    Excel,
    #[serde(rename = "csv")]
    Csv,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum StorageStatus {
    #[serde(rename = "ready")]
    Ready,
    #[serde(rename = "unavailable")]
    Unavailable,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct SystemInfo {
    pub(crate) app_version: String,
    pub(crate) api_version: String,
    pub(crate) platform: String,
    pub(crate) storage: StorageStatus,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Theme {
    #[serde(rename = "system")]
    System,
    #[serde(rename = "light")]
    Light,
    #[serde(rename = "dark")]
    Dark,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum TlsVerification {
    #[serde(rename = "full")]
    Full,
    #[serde(rename = "ca")]
    Ca,
    #[serde(rename = "none")]
    None,
}

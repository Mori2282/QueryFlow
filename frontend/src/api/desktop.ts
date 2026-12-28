import { invoke } from "@tauri-apps/api/core";
import type {
  AppSettings,
  CatalogRefresh,
  CatalogScopeUpdate,
  CatalogState,
  ConnectionFileChoice,
  ConnectionProfile,
  CredentialInput,
  CredentialState,
  DiscoverySelection,
  DiscoverySnapshot,
  ErrorDetail,
  ErrorResponse,
  FilePickKind,
  ProbeSnapshot,
  ProfileDeletion,
  ProfileInput,
  ProfileUpdate,
  ProfileVersion,
  ReadConsent,
  ReadJob,
  ReadPreview,
  ReadScope,
  ReadStatus,
  SettingsPatch,
  SystemInfo,
} from "./contracts";

// Core allows one request at a time. Polls and settings writes share this queue.
let lastRequest: Promise<unknown> = Promise.resolve();

function fromDesktop<T>(operation: () => Promise<T>): Promise<T> {
  const pending = lastRequest.then(operation, operation);
  lastRequest = pending;
  return pending;
}

export function getSystemInfo(): Promise<SystemInfo> {
  return fromDesktop(() => invoke<SystemInfo>("get_system_info"));
}

export function getSettings(): Promise<AppSettings> {
  return fromDesktop(() => invoke<AppSettings>("get_settings"));
}

export function updateSettings(patch: SettingsPatch): Promise<AppSettings> {
  return fromDesktop(() => invoke<AppSettings>("update_settings", { patch }));
}

export function startDiscovery(
  selection: DiscoverySelection,
): Promise<DiscoverySnapshot> {
  return fromDesktop(() =>
    invoke<DiscoverySnapshot>("start_discovery", { selection }),
  );
}

export function getDiscovery(id: string): Promise<DiscoverySnapshot> {
  return fromDesktop(() => invoke<DiscoverySnapshot>("get_discovery", { id }));
}

export function cancelDiscovery(id: string): Promise<DiscoverySnapshot> {
  return fromDesktop(() =>
    invoke<DiscoverySnapshot>("cancel_discovery", { id }),
  );
}

export function selectDiscoveryFiles(
  kind: FilePickKind,
): Promise<DiscoverySnapshot | null> {
  // Keep the modal outside the request queue. Runtime health and job polling stay responsive.
  return invoke<DiscoverySnapshot | null>("select_discovery_files", { kind });
}

export function listConnectionProfiles(): Promise<ConnectionProfile[]> {
  return fromDesktop(() =>
    invoke<ConnectionProfile[]>("list_connection_profiles"),
  );
}

export function getReadStatus(id: string) {
  return fromDesktop(() => invoke<ReadStatus>("get_read_status", { id }));
}
export function previewReadCheck(id: string, value: ReadScope) {
  return fromDesktop(() =>
    invoke<ReadPreview>("preview_read_check", { id, value }),
  );
}
export function confirmReadCheck(id: string, value: ReadConsent) {
  return fromDesktop(() =>
    invoke<ReadJob>("confirm_read_check", { id, value }),
  );
}
export function getReadCheck(id: string, job: string) {
  return fromDesktop(() => invoke<ReadJob>("get_read_check", { id, job }));
}
export function cancelReadCheck(id: string, job: string) {
  return fromDesktop(() => invoke<ReadJob>("cancel_read_check", { id, job }));
}

export function getSchemaCatalog(id: string) {
  return fromDesktop(() =>
    invoke<CatalogState | null>("get_schema_catalog", { id }),
  );
}

export function refreshSchemaCatalog(id: string, value: CatalogRefresh) {
  return fromDesktop(() =>
    invoke<CatalogState>("refresh_schema_catalog", { id, value }),
  );
}

export function cancelSchemaCatalog(id: string, operation: string) {
  return fromDesktop(() =>
    invoke<CatalogState>("cancel_schema_catalog", { id, operation }),
  );
}

export function updateSchemaScope(id: string, value: CatalogScopeUpdate) {
  return fromDesktop(() =>
    invoke<CatalogState>("update_schema_scope", { id, value }),
  );
}

export function createConnectionProfile(
  value: ProfileInput,
): Promise<ConnectionProfile> {
  return fromDesktop(() =>
    invoke<ConnectionProfile>("create_connection_profile", { value }),
  );
}

export function updateConnectionProfile(
  id: string,
  value: ProfileUpdate,
): Promise<ConnectionProfile> {
  return fromDesktop(() =>
    invoke<ConnectionProfile>("update_connection_profile", { id, value }),
  );
}

export function deleteConnectionProfile(
  id: string,
  value: ProfileVersion,
): Promise<ProfileDeletion> {
  return fromDesktop(() =>
    invoke<ProfileDeletion>("delete_connection_profile", { id, value }),
  );
}

export function getConnectionCredentialState(
  id: string,
): Promise<CredentialState> {
  return fromDesktop(() =>
    invoke<CredentialState>("get_connection_credential_state", { id }),
  );
}

export function setConnectionCredential(
  id: string,
  value: CredentialInput,
): Promise<CredentialState> {
  return fromDesktop(() =>
    invoke<CredentialState>("set_connection_credential", { id, value }),
  );
}

export function clearConnectionCredential(
  id: string,
  value: ProfileVersion,
): Promise<CredentialState> {
  return fromDesktop(() =>
    invoke<CredentialState>("clear_connection_credential", { id, value }),
  );
}

export function selectConnectionSqliteFile(): Promise<ConnectionFileChoice | null> {
  return invoke<ConnectionFileChoice | null>("select_connection_sqlite_file");
}

export function startConnectionProbe(
  id: string,
  value: ProfileVersion,
): Promise<ProbeSnapshot> {
  return fromDesktop(() =>
    invoke<ProbeSnapshot>("start_connection_probe", { id, value }),
  );
}

export function getConnectionProbe(id: string): Promise<ProbeSnapshot | null> {
  return fromDesktop(() =>
    invoke<ProbeSnapshot | null>("get_connection_probe", { id }),
  );
}

export function cancelConnectionProbe(
  id: string,
  probe_id: string,
): Promise<ProbeSnapshot> {
  return fromDesktop(() =>
    invoke<ProbeSnapshot>("cancel_connection_probe", { id, probe_id }),
  );
}

function isDetail(item: unknown): item is ErrorDetail {
  return (
    typeof item === "object" &&
    item !== null &&
    "field" in item &&
    typeof item.field === "string" &&
    "message" in item &&
    typeof item.message === "string"
  );
}

export function describeError(error: unknown): ErrorResponse {
  if (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string" &&
    "details" in error &&
    Array.isArray(error.details) &&
    error.details.every(isDetail) &&
    "request_id" in error &&
    typeof error.request_id === "string" &&
    "retryable" in error &&
    typeof error.retryable === "boolean"
  ) {
    return {
      code: error.code,
      message: error.message,
      details: error.details,
      request_id: error.request_id,
      retryable: error.retryable,
    };
  }
  return {
    code: "ipc_unavailable",
    message: "Desktop IPC is unavailable.",
    details: [],
    request_id: crypto.randomUUID(),
    retryable: false,
  };
}

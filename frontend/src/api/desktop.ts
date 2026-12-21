import { invoke } from "@tauri-apps/api/core";
import type {
  AppSettings,
  DiscoverySelection,
  DiscoverySnapshot,
  ErrorDetail,
  ErrorResponse,
  FilePickKind,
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

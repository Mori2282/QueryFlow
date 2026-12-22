// Generated from FastAPI OpenAPI. Run python -m app.export_contracts in backend/.

export interface AppSettings {
  theme: Theme;
  locale: Locale;
  onboarding_completed: boolean;
  appearance: Appearance;
  startup_effects: boolean;
}

export interface Appearance {
  accent: string;
  opacity: number;
  glass: number;
  blur: number;
  glow: number;
  radius: number;
  density: Density;
  motion: MotionMode;
  speed: number;
  ambient: boolean;
  spotlight: boolean;
  parallax: boolean;
  page_transitions: boolean;
}

export type Authentication = "password" | "integrated" | "none";

export type Confidence = "low" | "medium" | "high";

export interface ConnectionFileChoice {
  id: string;
  file_name: string;
}

export interface ConnectionFileRequest {
  path: string;
}

export type ConnectionKind = "postgresql" | "sql_server" | "sqlite";

export interface ConnectionProfile {
  id: string;
  revision: number;
  settings: ProfileSettings;
  file_name: string | null;
  state: ConnectionState;
}

export type ConnectionState = "unverified";

export interface CredentialInput {
  revision: number;
  password: string;
  storage: CredentialStorage;
}

export interface CredentialState {
  status: CredentialStatus;
}

export type CredentialStatus =
  | "not_required"
  | "missing"
  | "stored"
  | "session"
  | "unavailable";

export type CredentialStorage = "windows" | "session";

export type Density = "compact" | "comfortable" | "spacious";

export interface DiscoveryMetadata {
  infobase_kind?: "file" | "server" | "published" | null;
  driver_major?: 17 | 18 | null;
  compatible_driver?: boolean | null;
  file_name?: string | null;
  format_verified?: boolean | null;
}

export type DiscoveryMethod =
  | "processes"
  | "services"
  | "registry"
  | "configuration"
  | "drivers"
  | "listeners"
  | "files";

export type DiscoveryMode = "combined" | "quick" | "selective";

export interface DiscoveryResult {
  id: string;
  source_type: SourceType;
  product_name: string;
  object_kind: ObjectKind;
  status: DiscoveryStatus;
  confidence: Confidence;
  methods: DiscoveryMethod[];
  requires_configuration: boolean;
  detected_at: string;
  version?: string | null;
  instance_name?: string | null;
  host?: "127.0.0.1" | "::1" | null;
  port?: number | null;
  metadata?: DiscoveryMetadata;
}

export interface DiscoverySelection {
  consent: boolean;
  mode: DiscoveryMode;
  methods: DiscoveryMethod[];
}

export interface DiscoverySnapshot {
  id: string;
  status: JobStatus;
  started_at: string;
  elapsed_ms: number;
  methods: MethodProgress[];
  sources: DiscoveryResult[];
  found: number;
  duplicates: number;
  evidence_count: number;
  unavailable_methods: number;
  failed_methods: number;
  limited: boolean;
}

export type DiscoveryStatus =
  | "installed"
  | "registered"
  | "detected"
  | "running"
  | "stopped"
  | "client_detected"
  | "listening"
  | "unsupported";

export interface ErrorDetail {
  field: string;
  message: string;
}

export interface ErrorResponse {
  code: string;
  message: string;
  details: ErrorDetail[];
  request_id: string;
  retryable: boolean;
}

export type FilePickKind = "file" | "directory";

export interface FileSelection {
  kind: FilePickKind;
  path: string;
}

export interface HealthResponse {
  status: "ok";
}

export type JobStatus =
  | "running"
  | "cancelling"
  | "completed"
  | "partial"
  | "failed"
  | "cancelled";

export type Locale = "ru" | "en";

export interface MethodProgress {
  method: DiscoveryMethod;
  status: MethodStatus;
  elapsed_ms: number;
  observations: number;
}

export type MethodStatus =
  | "pending"
  | "running"
  | "completed"
  | "unavailable"
  | "failed"
  | "timed_out"
  | "cancelled"
  | "limited";

export type MotionMode = "static" | "subtle" | "balanced" | "cinematic";

export type ObjectKind =
  | "instance"
  | "process"
  | "client"
  | "driver"
  | "platform"
  | "infobase"
  | "listener"
  | "file";

export type ProbeCode =
  | "ok"
  | "cancelled"
  | "timeout"
  | "driver_missing"
  | "password_required"
  | "dns_failed"
  | "server_unavailable"
  | "auth_failed"
  | "database_not_found"
  | "permission_denied"
  | "tls_error"
  | "file_missing"
  | "file_changed"
  | "file_invalid"
  | "file_unavailable"
  | "file_reselect"
  | "credential_store_unavailable"
  | "incompatible"
  | "internal_error";

export interface ProbeResult {
  code: ProbeCode;
  elapsed_ms: number;
}

export interface ProbeSnapshot {
  id: string;
  profile_revision: number;
  status: ProbeStatus;
  result: ProbeResult | null;
}

export type ProbeStatus = "running" | "cancelling" | "finished" | "stale";

export interface ProfileDeletion {
  id: string;
}

export interface ProfileInput {
  settings: ProfileSettings;
  file_selection_id?: string | null;
}

export interface ProfileSettings {
  kind: ConnectionKind;
  name: string;
  timeout_seconds: number;
  auth: Authentication;
  tls: TlsVerification;
  host?: string | null;
  port?: number | null;
  instance?: string | null;
  database?: string | null;
  username?: string | null;
}

export interface ProfileUpdate {
  settings: ProfileSettings;
  file_selection_id?: string | null;
  revision: number;
}

export interface ProfileVersion {
  revision: number;
}

export interface SettingsPatch {
  theme?: Theme;
  locale?: Locale;
  onboarding_completed?: boolean;
  appearance?: Appearance;
  startup_effects?: boolean;
}

export type SourceType =
  | "postgresql"
  | "sql_server"
  | "ssms"
  | "one_c"
  | "unknown"
  | "sqlite"
  | "excel"
  | "csv";

export type StorageStatus = "ready" | "unavailable";

export interface SystemInfo {
  app_version: string;
  api_version: string;
  platform: string;
  storage: StorageStatus;
}

export type Theme = "system" | "light" | "dark";

export type TlsVerification = "full" | "ca" | "none";

export const defaultAppearance: Readonly<Appearance> = {
  accent: "#a58aff",
  opacity: 86,
  glass: 60,
  blur: 14,
  glow: 50,
  radius: 18,
  density: "comfortable",
  motion: "balanced",
  speed: 100,
  ambient: true,
  spotlight: true,
  parallax: true,
  page_transitions: true,
};

export const appearanceRanges = {
  opacity: [76.0, 100.0],
  glass: [0.0, 100.0],
  blur: [0.0, 20.0],
  glow: [0.0, 100.0],
  radius: [8.0, 26.0],
  speed: [60.0, 140.0],
} as const;

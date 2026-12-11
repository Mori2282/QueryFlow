// Generated from FastAPI OpenAPI. Run python -m app.export_contracts in backend/.

export interface AppSettings {
  theme: Theme;
  locale: Locale;
  onboarding_completed: boolean;
}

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

export interface HealthResponse {
  status: "ok";
}

export type Locale = "ru" | "en";

export interface SettingsPatch {
  theme?: Theme;
  locale?: Locale;
  onboarding_completed?: boolean;
}

export type StorageStatus = "ready" | "unavailable";

export interface SystemInfo {
  app_version: string;
  api_version: string;
  platform: string;
  storage: StorageStatus;
}

export type Theme = "system" | "light" | "dark";

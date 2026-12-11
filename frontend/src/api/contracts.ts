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

export type Density = "compact" | "comfortable" | "spacious";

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

export type MotionMode = "static" | "subtle" | "balanced" | "cinematic";

export interface SettingsPatch {
  theme?: Theme;
  locale?: Locale;
  onboarding_completed?: boolean;
  appearance?: Appearance;
  startup_effects?: boolean;
}

export type StorageStatus = "ready" | "unavailable";

export interface SystemInfo {
  app_version: string;
  api_version: string;
  platform: string;
  storage: StorageStatus;
}

export type Theme = "system" | "light" | "dark";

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

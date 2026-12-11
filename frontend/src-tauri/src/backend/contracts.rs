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
#[serde(deny_unknown_fields)]
pub(crate) struct HealthResponse {
    pub(crate) status: String,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) enum Locale {
    #[serde(rename = "ru")]
    Ru,
    #[serde(rename = "en")]
    En,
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

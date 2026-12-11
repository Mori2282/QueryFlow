from enum import StrEnum

from pydantic import BaseModel, ConfigDict, StrictBool


class Theme(StrEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


class Locale(StrEnum):
    RU = "ru"
    EN = "en"


class StorageStatus(StrEnum):
    READY = "ready"
    UNAVAILABLE = "unavailable"


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Theme
    locale: Locale
    onboarding_completed: StrictBool


class SettingsPatch(AppSettings):
    theme: Theme = Theme.SYSTEM
    locale: Locale = Locale.RU
    onboarding_completed: StrictBool = False


class SystemInfo(BaseModel):
    app_version: str
    api_version: str
    platform: str
    storage: StorageStatus


class ErrorDetail(BaseModel):
    field: str
    message: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail]
    request_id: str
    retryable: bool

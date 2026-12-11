from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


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


class Density(StrEnum):
    COMPACT = "compact"
    COMFORTABLE = "comfortable"
    SPACIOUS = "spacious"


class MotionMode(StrEnum):
    STATIC = "static"
    SUBTLE = "subtle"
    BALANCED = "balanced"
    CINEMATIC = "cinematic"


class Appearance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accent: Annotated[str, Field(strict=True, pattern=r"^#[0-9a-fA-F]{6}$")]
    opacity: Annotated[int, Field(strict=True, ge=76, le=100)]
    glass: Annotated[int, Field(strict=True, ge=0, le=100)]
    blur: Annotated[int, Field(strict=True, ge=0, le=20)]
    glow: Annotated[int, Field(strict=True, ge=0, le=100)]
    radius: Annotated[int, Field(strict=True, ge=8, le=26)]
    density: Density
    motion: MotionMode
    speed: Annotated[int, Field(strict=True, ge=60, le=140)]
    ambient: StrictBool
    spotlight: StrictBool
    parallax: StrictBool
    page_transitions: StrictBool

    @field_validator("accent")
    @classmethod
    def normalize_accent(cls, value: str) -> str:
        return value.lower()


DEFAULT_APPEARANCE = Appearance(
    accent="#a58aff",
    opacity=86,
    glass=60,
    blur=14,
    glow=50,
    radius=18,
    density=Density.COMFORTABLE,
    motion=MotionMode.BALANCED,
    speed=100,
    ambient=True,
    spotlight=True,
    parallax=True,
    page_transitions=True,
)


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Theme
    locale: Locale
    onboarding_completed: StrictBool
    appearance: Appearance
    startup_effects: StrictBool


class SettingsPatch(AppSettings):
    theme: Theme = Theme.SYSTEM
    locale: Locale = Locale.RU
    onboarding_completed: StrictBool = False
    appearance: Appearance = DEFAULT_APPEARANCE
    startup_effects: StrictBool = True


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

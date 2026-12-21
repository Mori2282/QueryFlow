from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.discovery.domain import DiscoveryMethod

SYSTEM_METHODS = tuple(
    method for method in DiscoveryMethod if method != DiscoveryMethod.FILES
)


class DiscoveryMode(StrEnum):
    COMBINED = "combined"
    QUICK = "quick"
    SELECTIVE = "selective"


class DiscoverySelection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    consent: StrictBool
    mode: DiscoveryMode
    methods: tuple[DiscoveryMethod, ...] = Field(max_length=len(SYSTEM_METHODS))


class ConsentRequired(ValueError):
    pass


class InvalidSelection(ValueError):
    pass


def selected_methods(selection: DiscoverySelection) -> tuple[DiscoveryMethod, ...]:
    if not selection.consent:
        raise ConsentRequired
    if selection.mode == DiscoveryMode.SELECTIVE:
        if not selection.methods or len(set(selection.methods)) != len(
            selection.methods
        ):
            raise InvalidSelection
        if DiscoveryMethod.FILES in selection.methods:
            raise InvalidSelection
        return selection.methods
    if selection.methods:
        raise InvalidSelection
    if selection.mode == DiscoveryMode.QUICK:
        return (
            DiscoveryMethod.PROCESSES,
            DiscoveryMethod.SERVICES,
            DiscoveryMethod.REGISTRY,
        )
    return SYSTEM_METHODS

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.contracts import ErrorResponse
from app.catalog import SchemaCatalog
from app.connections.credentials import (
    CredentialInput,
    CredentialNotRequired,
    CredentialState,
    CredentialUnavailable,
    ProfileVersion,
)
from app.connections.domain import ConnectionProfile, ProfileInput, ProfileUpdate
from app.connections.repository import ProfileConflict, ProfileLimit, ProfileNotFound
from app.connections.service import (
    ConnectionFileChoice,
    ConnectionManager,
    FileSelectionRequired,
    InvalidSqliteFile,
)
from app.connectors.jobs import ProbeBusy, ProbeJobs, ProbeNotFound, ProbeSnapshot

CONNECTION_ROUTE = "/connection-profiles"

CONNECTION_ERRORS: dict[type[Exception], tuple[int, str, str, bool]] = {
    ProbeBusy: (
        409,
        "connection_probe_busy",
        "Another connection check is running.",
        True,
    ),
    ProbeNotFound: (
        404,
        "connection_probe_not_found",
        "Connection check was not found.",
        False,
    ),
    ProfileNotFound: (
        404,
        "profile_not_found",
        "Connection profile was not found.",
        False,
    ),
    ProfileConflict: (
        409,
        "profile_conflict",
        "Reload the profile before applying changes.",
        False,
    ),
    ProfileLimit: (
        409,
        "profile_limit",
        "The connection profile limit was reached.",
        False,
    ),
    FileSelectionRequired: (
        422,
        "profile_file_selection_required",
        "Choose the SQLite file again.",
        False,
    ),
    InvalidSqliteFile: (
        422,
        "profile_invalid_sqlite",
        "Choose an accessible local SQLite file.",
        False,
    ),
    CredentialNotRequired: (
        409,
        "profile_credential_not_required",
        "The profile does not use a password.",
        False,
    ),
    CredentialUnavailable: (
        503,
        "credential_store_unavailable",
        "Windows Credential Manager is unavailable.",
        True,
    ),
}


class ConnectionFileRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=3, max_length=2048, repr=False)


class ProfileDeletion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID


def connection_router(
    manager: ConnectionManager, probes: ProbeJobs, catalog: SchemaCatalog
) -> APIRouter:
    router = APIRouter(
        prefix=CONNECTION_ROUTE,
        responses={
            422: {
                "model": ErrorResponse,
                "description": "Invalid connection profile request",
            },
            503: {"model": ErrorResponse, "description": "Local storage unavailable"},
        },
    )

    @router.get("")
    def list_profiles() -> list[ConnectionProfile]:
        return manager.list()

    @router.post("", status_code=201)
    def create_profile(value: ProfileInput) -> ConnectionProfile:
        return manager.create(value)

    @router.post("/files", status_code=201)
    def select_file(value: ConnectionFileRequest) -> ConnectionFileChoice:
        return manager.select_file(Path(value.path))

    @router.put("/{id}")
    def update_profile(id: UUID, value: ProfileUpdate) -> ConnectionProfile:
        profile = manager.update(id, value)
        catalog.invalidate(id)
        return profile

    @router.delete("/{id}")
    def delete_profile(id: UUID, value: ProfileVersion) -> ProfileDeletion:
        manager.delete(id, value.revision)
        catalog.invalidate(id)
        return ProfileDeletion(id=id)

    @router.get("/{id}/credential")
    def get_credential_state(id: UUID) -> CredentialState:
        return manager.credential_state(id)

    @router.put("/{id}/credential")
    def set_credential(id: UUID, value: CredentialInput) -> CredentialState:
        state = manager.set_credential(id, value)
        catalog.invalidate(id)
        return state

    @router.delete("/{id}/credential")
    def clear_credential(id: UUID, value: ProfileVersion) -> CredentialState:
        state = manager.clear_credential(id, value.revision)
        catalog.invalidate(id)
        return state

    @router.post("/{id}/probe", status_code=202)
    def start_probe(id: UUID, value: ProfileVersion) -> ProbeSnapshot:
        return probes.start(id, value.revision)

    @router.get("/{id}/probe")
    def get_probe(id: UUID) -> ProbeSnapshot | None:
        return probes.current(id)

    @router.post("/{id}/probe/{probe_id}/cancel")
    def cancel_probe(id: UUID, probe_id: UUID) -> ProbeSnapshot:
        return probes.cancel(id, probe_id)

    return router

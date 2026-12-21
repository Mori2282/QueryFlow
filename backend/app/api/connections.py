from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.contracts import ErrorResponse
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

CONNECTION_ROUTE = "/connection-profiles"

CONNECTION_ERRORS: dict[type[Exception], tuple[int, str, str, bool]] = {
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


def connection_router(manager: ConnectionManager) -> APIRouter:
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
        return manager.update(id, value)

    @router.delete("/{id}")
    def delete_profile(id: UUID, value: ProfileVersion) -> ProfileDeletion:
        manager.delete(id, value.revision)
        return ProfileDeletion(id=id)

    @router.get("/{id}/credential")
    def get_credential_state(id: UUID) -> CredentialState:
        return manager.credential_state(id)

    @router.put("/{id}/credential")
    def set_credential(id: UUID, value: CredentialInput) -> CredentialState:
        return manager.set_credential(id, value)

    @router.delete("/{id}/credential")
    def clear_credential(id: UUID, value: ProfileVersion) -> CredentialState:
        return manager.clear_credential(id, value.revision)

    return router

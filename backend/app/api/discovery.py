from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.api.contracts import ErrorResponse
from app.discovery.file_sources import FileProvider, FileSelection
from app.discovery.jobs import DiscoveryJobs, DiscoverySnapshot, JobBusy, JobNotFound
from app.discovery.selection import (
    ConsentRequired,
    DiscoverySelection,
    InvalidSelection,
)


class DiscoveryRequestError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, retryable: bool = False
    ) -> None:
        super().__init__(code)
        self.status, self.code, self.message, self.retryable = (
            status,
            code,
            message,
            retryable,
        )


def discovery_router(jobs: DiscoveryJobs) -> APIRouter:
    router = APIRouter(
        prefix="/discovery/jobs",
        responses={
            422: {"model": ErrorResponse, "description": "Invalid discovery request"},
        },
    )
    missing: dict[int | str, dict[str, Any]] = {
        404: {"model": ErrorResponse, "description": "Discovery job not found"}
    }

    @router.post(
        "",
        status_code=202,
        response_model=DiscoverySnapshot,
        responses={
            403: {
                "model": ErrorResponse,
                "description": "Local discovery consent required",
            },
            409: {
                "model": ErrorResponse,
                "description": "Discovery is already running",
            },
        },
    )
    async def start_discovery(selection: DiscoverySelection) -> DiscoverySnapshot:
        try:
            return jobs.start(selection)
        except ConsentRequired:
            raise DiscoveryRequestError(
                403,
                "discovery_consent_required",
                "Local discovery requires explicit consent.",
            ) from None
        except InvalidSelection:
            raise DiscoveryRequestError(
                422,
                "discovery_invalid_selection",
                "Select valid local discovery methods.",
            ) from None
        except JobBusy:
            raise DiscoveryRequestError(
                409, "discovery_busy", "Discovery is already running.", retryable=True
            ) from None

    @router.post(
        "/files",
        status_code=202,
        response_model=DiscoverySnapshot,
        responses={
            409: {
                "model": ErrorResponse,
                "description": "Discovery is already running",
            },
        },
    )
    async def discover_selected_files(selection: FileSelection) -> DiscoverySnapshot:
        try:
            return jobs.start_files(FileProvider(selection))
        except JobBusy:
            raise DiscoveryRequestError(
                409, "discovery_busy", "Discovery is already running.", retryable=True
            ) from None

    @router.get("/{id}", response_model=DiscoverySnapshot, responses=missing)
    async def read_discovery(id: UUID) -> DiscoverySnapshot:
        try:
            return jobs.snapshot(id)
        except JobNotFound:
            raise DiscoveryRequestError(
                404, "discovery_not_found", "Discovery job was not found."
            ) from None

    @router.post("/{id}/cancel", response_model=DiscoverySnapshot, responses=missing)
    async def cancel_discovery(id: UUID) -> DiscoverySnapshot:
        try:
            return jobs.cancel(id)
        except JobNotFound:
            raise DiscoveryRequestError(
                404, "discovery_not_found", "Discovery job was not found."
            ) from None

    return router

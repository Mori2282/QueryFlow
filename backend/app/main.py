import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hmac import compare_digest
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Request, Response, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from app.api.contracts import (
    AppSettings,
    ErrorDetail,
    ErrorResponse,
    SettingsPatch,
    StorageStatus,
    SystemInfo,
)
from app.api.health import router as health_router
from app.storage import SettingsStore, StorageUnavailable


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    *,
    details: list[ErrorDetail] | None = None,
    retryable: bool = False,
) -> JSONResponse:
    error = ErrorResponse(
        code=code,
        message=message,
        details=details or [],
        request_id=request.state.request_id,
        retryable=retryable,
    )
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(
        error.model_dump(mode="json"), status_code=status, headers=headers
    )


def create_app(*, token: str, port: int, data_dir: Path, app_version: str) -> FastAPI:
    store = SettingsStore(data_dir)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            store.migrate()
        except StorageUnavailable:
            pass  # Keep the API available to report storage failure safely.
        try:
            yield
        finally:
            store.close()

    app = FastAPI(
        title="QueryFlow Local API",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        dependencies=[Security(HTTPBearer(auto_error=False))],
        responses={
            400: {"model": ErrorResponse, "description": "Invalid Host or Origin"},
            401: {"model": ErrorResponse, "description": "Invalid authorization"},
            500: {"model": ErrorResponse, "description": "Unexpected service failure"},
        },
    )
    expected_host = f"127.0.0.1:{port}"
    expected_authorization = f"Bearer {token}".encode("ascii")

    @app.middleware("http")
    async def secure_request(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request.state.request_id = str(uuid4())
        response: Response
        if (
            request.headers.getlist("host") != [expected_host]
            or "origin" in request.headers
        ):
            response = error_response(
                request,
                400,
                "invalid_request_origin",
                "Invalid request Host or Origin.",
            )
        else:
            authorization = request.headers.getlist("authorization")
            if len(authorization) != 1 or not compare_digest(
                authorization[0].encode("latin-1"), expected_authorization
            ):
                response = error_response(
                    request,
                    401,
                    "unauthorized",
                    "Valid session authorization is required.",
                )
            else:
                try:
                    response = await call_next(request)
                except Exception:
                    response = error_response(
                        request,
                        500,
                        "internal_error",
                        "An internal service error occurred.",
                    )
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, error: RequestValidationError
    ) -> Response:
        # Report known fields only. Validation exceptions can contain raw input.
        known = {
            "theme",
            "locale",
            "onboarding_completed",
            "appearance",
            "startup_effects",
        }
        invalid = {
            entry["loc"][1]
            for entry in error.errors()
            if len(entry["loc"]) > 1 and entry["loc"][1] in known
        }
        return error_response(
            request,
            422,
            "validation_error",
            "The settings update is invalid.",
            details=[
                ErrorDetail(field=str(field), message="Invalid value.")
                for field in sorted(invalid)
            ],
        )

    @app.exception_handler(StorageUnavailable)
    async def storage_error(request: Request, _: StorageUnavailable) -> Response:
        return error_response(
            request,
            503,
            "storage_unavailable",
            "Application settings storage is unavailable.",
            retryable=store.ready,
        )

    @app.exception_handler(HTTPException)
    async def routing_error(request: Request, error: HTTPException) -> Response:
        return error_response(
            request,
            error.status_code,
            "http_error",
            "The requested operation is unavailable.",
        )

    api = APIRouter(prefix="/api/v1")
    storage_response = {
        "model": ErrorResponse,
        "description": "Settings storage unavailable",
    }

    @api.get("/system/info", response_model=SystemInfo)
    def system_info() -> SystemInfo:
        return SystemInfo(
            app_version=app_version,
            api_version=app.version,
            platform=sys.platform,
            storage=StorageStatus.READY if store.ready else StorageStatus.UNAVAILABLE,
        )

    @api.get("/settings", response_model=AppSettings, responses={503: storage_response})
    def get_settings() -> AppSettings:
        return store.access()

    @api.patch(
        "/settings",
        response_model=AppSettings,
        responses={
            503: storage_response,
            422: {"model": ErrorResponse, "description": "Invalid settings update"},
        },
    )
    def update_settings(patch: SettingsPatch) -> AppSettings:
        return store.access(patch)

    app.include_router(health_router)
    app.include_router(api)
    return app

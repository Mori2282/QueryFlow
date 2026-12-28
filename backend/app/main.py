import asyncio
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

from app.api.catalog import CATALOG_ERRORS, catalog_router
from app.api.connections import CONNECTION_ERRORS, CONNECTION_ROUTE, connection_router
from app.api.contracts import (
    AppSettings,
    ErrorDetail,
    ErrorResponse,
    SettingsPatch,
    StorageStatus,
    SystemInfo,
)
from app.api.discovery import DiscoveryRequestError, discovery_router
from app.api.health import router as health_router
from app.api.read_check import read_check_router
from app.catalog import SchemaCatalog
from app.connections.credentials import CredentialStore
from app.connections.repository import ProfileRepository
from app.connections.service import ConnectionManager
from app.connectors.jobs import ProbeJobs
from app.discovery.domain import ProviderRegistry
from app.discovery.jobs import DiscoveryJobs
from app.discovery.providers import platform_registry
from app.query_execution.contracts import QueryFailure
from app.query_execution.service import QueryExecutor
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


def create_app(
    *,
    token: str,
    port: int,
    data_dir: Path,
    app_version: str,
    discovery_registry: ProviderRegistry | None = None,
    credential_store: CredentialStore | None = None,
) -> FastAPI:
    store = SettingsStore(data_dir)
    discovery = DiscoveryJobs(discovery_registry or platform_registry())
    connections = ConnectionManager(
        ProfileRepository(store), credentials=credential_store
    )
    probes = ProbeJobs(connections)
    catalog = SchemaCatalog(connections)
    queries = QueryExecutor(connections, catalog)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            store.migrate()
        except StorageUnavailable:
            pass  # Keep the API available to report storage failure safely.
        try:
            yield
        finally:
            try:
                await asyncio.to_thread(queries.close)
                await asyncio.gather(
                    discovery.close(),
                    asyncio.to_thread(probes.close),
                    asyncio.to_thread(catalog.close),
                )
            finally:
                connections.close()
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
    app.state.query_executor = queries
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
        if request.url.path.startswith(f"/api/v1{CONNECTION_ROUTE}"):
            return error_response(
                request,
                422,
                "validation_error",
                "The connection profile request is invalid.",
            )
        if request.url.path.startswith("/api/v1/discovery/"):
            return error_response(
                request, 422, "validation_error", "The discovery request is invalid."
            )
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
            "Application storage is unavailable.",
            retryable=store.ready,
        )

    @app.exception_handler(DiscoveryRequestError)
    async def discovery_error(
        request: Request, error: DiscoveryRequestError
    ) -> Response:
        return error_response(
            request, error.status, error.code, error.message, retryable=error.retryable
        )

    source_errors = CONNECTION_ERRORS | CATALOG_ERRORS

    @app.exception_handler(QueryFailure)
    async def query_error(request: Request, error: QueryFailure) -> Response:
        return error_response(
            request,
            409,
            error.code.value,
            "The read check is unavailable. Check the current scope and request a new preview.",
        )

    async def connection_error(request: Request, error: Exception) -> Response:
        status, code, message, retryable = source_errors[type(error)]
        return error_response(request, status, code, message, retryable=retryable)

    for problem in source_errors:
        app.add_exception_handler(problem, connection_error)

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

    api.include_router(discovery_router(discovery))
    api.include_router(connection_router(connections, probes, catalog))
    api.include_router(catalog_router(catalog))
    api.include_router(read_check_router(catalog, queries))
    app.include_router(health_router)
    app.include_router(api)
    return app

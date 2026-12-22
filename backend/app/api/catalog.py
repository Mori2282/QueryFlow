from uuid import UUID

from fastapi import APIRouter

from app.api.connections import CONNECTION_ROUTE
from app.api.contracts import ErrorResponse
from app.catalog import (
    CatalogBusy,
    CatalogConflict,
    CatalogConsentRequired,
    CatalogRefresh,
    CatalogScopeInvalid,
    CatalogScopeUpdate,
    CatalogState,
    SchemaCatalog,
)

CATALOG_ERRORS: dict[type[Exception], tuple[int, str, str, bool]] = {
    CatalogBusy: (409, "catalog_busy", "Another catalog refresh is running.", True),
    CatalogConflict: (
        409,
        "catalog_conflict",
        "Reload the catalog before applying changes.",
        False,
    ),
    CatalogConsentRequired: (
        422,
        "catalog_consent_required",
        "Confirm the metadata read.",
        False,
    ),
    CatalogScopeInvalid: (
        422,
        "catalog_scope_invalid",
        "Choose columns from the current complete schema.",
        False,
    ),
}


def catalog_router(catalog: SchemaCatalog) -> APIRouter:
    router = APIRouter(
        prefix=f"{CONNECTION_ROUTE}/{{id}}/catalog",
        responses={
            404: {
                "model": ErrorResponse,
                "description": "Connection profile unavailable",
            },
            409: {"model": ErrorResponse, "description": "Catalog conflict"},
            422: {"model": ErrorResponse, "description": "Invalid catalog request"},
        },
    )

    @router.get("")
    def get_catalog(id: UUID) -> CatalogState | None:
        return catalog.read(id)

    @router.post("", status_code=202)
    def refresh_catalog(id: UUID, value: CatalogRefresh) -> CatalogState:
        return catalog.refresh(id, value)

    @router.post("/{operation}/cancel")
    def cancel_catalog(id: UUID, operation: UUID) -> CatalogState:
        return catalog.cancel(id, operation)

    @router.put("/scope")
    def update_catalog_scope(id: UUID, value: CatalogScopeUpdate) -> CatalogState:
        return catalog.set_scope(id, value)

    return router

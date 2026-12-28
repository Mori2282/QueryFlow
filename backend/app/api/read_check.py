"""Only the ordered first selected PK, with ordinary Guard and executor consent."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from time import monotonic
from uuid import UUID

from fastapi import APIRouter
from pydantic import StrictBool, StrictInt

from app.api.connections import CONNECTION_ROUTE
from app.api.contracts import ErrorResponse
from app.catalog import CatalogSnapshot, CatalogStatus, SchemaCatalog
from app.connections.domain import ConnectionKind
from app.connectors.domain import ProbeCode
from app.connectors.metadata import ColumnOrigin
from app.query_execution.contracts import (
    Digest,
    ExecutionModel,
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryJob,
    QueryLimits,
)
from app.query_execution.service import QueryExecutor

LIMITS = QueryLimits(rows=1, result_bytes=4096)


class ReadAvailability(StrEnum):
    UNAVAILABLE = "unavailable"
    REFRESH = "refresh"
    SELECT_KEY = "select_key"
    READY = "ready"
    STALE = "stale"


class ReadStatus(ExecutionModel):
    catalog: CatalogStatus | None
    availability: ReadAvailability
    valid_until: datetime | None
    scope_revision: UUID | None
    profile_revision: int | None


class ReadScope(ExecutionModel):
    scope_revision: UUID


class ReadConsent(ExecutionModel):
    validation_id: UUID
    query_version: Digest
    canonical_version: Digest
    consent: StrictBool


class ReadPreview(ExecutionModel):
    validation_id: UUID
    query_version: Digest
    canonical_version: Digest
    canonical_sql: str
    scope_revision: UUID
    schema_name: str
    relation: str
    column: str
    expires_in_seconds: int
    timeout_seconds: int
    result_bytes: int
    rows: int


class ReadOutcome(StrEnum):
    RUNNING = "running"
    VALUE = "value"
    EMPTY = "empty"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    STALE = "stale"


class ReadJob(ExecutionModel):
    id: UUID
    outcome: ReadOutcome
    value: StrictInt | None


def selected_key(snapshot: CatalogSnapshot) -> str | None:
    if (
        snapshot.dialect is not ConnectionKind.SQL_SERVER
        or len(snapshot.metadata.relations) != 1
    ):
        return None
    table = snapshot.metadata.relations[0]
    if not table.primary_key or len(table.primary_key.columns) != 1:
        return None
    key = table.primary_key.columns[0]
    if any(
        s.relation == table.name and key in s.columns for s in snapshot.selection
    ) and any(c.name == key and c.origin is ColumnOrigin.STORED for c in table.columns):
        return key
    return None


def present(job: QueryJob | None) -> ReadJob:
    if job is None:
        raise QueryFailure(QueryCode.PREVIEW_EXPIRED)
    result = job.result
    outcome = ReadOutcome.RUNNING
    value = None
    if result is not None:
        outcome = ReadOutcome.FAILED
        if (
            result.code == ProbeCode.OK
            and not result.truncated
            and len(result.columns) == 1
        ):
            if not result.rows:
                outcome = ReadOutcome.EMPTY
            elif (
                len(result.rows) == 1
                and type(result.rows[0][0]) is int
                and -(2**31) <= result.rows[0][0] < 2**31
            ):
                outcome = ReadOutcome.VALUE
                value = result.rows[0][0]
        elif result.code == ProbeCode.TIMEOUT:
            outcome = ReadOutcome.TIMEOUT
        elif result.code == ProbeCode.CANCELLED:
            outcome = ReadOutcome.CANCELLED
        elif result.code == QueryCode.STALE_SCOPE:
            outcome = ReadOutcome.STALE
    return ReadJob(id=job.id, outcome=outcome, value=value)


def read_check_router(catalog: SchemaCatalog, queries: QueryExecutor) -> APIRouter:
    router = APIRouter(
        prefix=f"{CONNECTION_ROUTE}/{{id}}/read-check",
        responses={status: {"model": ErrorResponse} for status in (404, 409, 422)},
    )

    @router.get("")
    def status(id: UUID) -> ReadStatus:
        state = catalog.read(id)
        snapshot = state.snapshot if state else None
        window = catalog.window_for(snapshot) if snapshot else None
        availability = ReadAvailability.UNAVAILABLE
        until = None
        if window:
            assert snapshot
            remaining = window.expires - monotonic()
            until = datetime.now(UTC) + timedelta(seconds=remaining)
            if remaining > LIMITS.timeout_seconds:
                availability = (
                    ReadAvailability.READY
                    if selected_key(snapshot)
                    else ReadAvailability.SELECT_KEY
                )
        elif state and state.status == CatalogStatus.STALE:
            availability = ReadAvailability.STALE
        elif catalog.endpoint_available(id):
            availability = ReadAvailability.REFRESH
        return ReadStatus(
            catalog=state.status if state else None,
            availability=availability,
            valid_until=until,
            scope_revision=snapshot.scope_revision if snapshot else None,
            profile_revision=snapshot.profile_revision if snapshot else None,
        )

    @router.post("/preview")
    def preview(id: UUID, scope: ReadScope) -> ReadPreview:
        state = catalog.read(id)
        snapshot = state.snapshot if state else None
        if snapshot is None or snapshot.scope_revision != scope.scope_revision:
            raise QueryFailure(QueryCode.STALE_SCOPE)
        key = selected_key(snapshot)
        schema = snapshot.metadata.schema_name
        window = catalog.window_for(snapshot)
        if (
            not key
            or not schema
            or not window
            or window.expires - monotonic() <= LIMITS.timeout_seconds
        ):
            raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
        table = snapshot.metadata.relations[0].name
        # Always delimit even though v1 inventory restricts identifiers.
        column, owner, relation = (
            "[" + s.replace("]", "]]") + "]" for s in (key, schema, table)
        )
        sql = f"SELECT TOP (1) {column} FROM {owner}.{relation} ORDER BY {column}"
        prepared = queries.preview(id, sql, LIMITS, read_check_snapshot=snapshot)
        info = prepared.validation
        if (
            not prepared.canonical_sql
            or not info.query_version
            or not info.canonical_version
        ):
            raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
        return ReadPreview(
            validation_id=info.validation_id,
            query_version=info.query_version,
            canonical_version=info.canonical_version,
            canonical_sql=prepared.canonical_sql,
            scope_revision=scope.scope_revision,
            schema_name=schema,
            relation=table,
            column=key,
            expires_in_seconds=prepared.expires_in_seconds,
            timeout_seconds=LIMITS.timeout_seconds,
            result_bytes=LIMITS.result_bytes,
            rows=LIMITS.rows,
        )

    @router.post("/confirm", status_code=202)
    def confirm(id: UUID, answer: ReadConsent) -> ReadJob:
        validated = QueryConfirmation(
            source_id=id, parameters=(), **answer.model_dump()
        )
        return present(queries.start(validated, read_check=True))

    @router.get("/jobs/{job}")
    def poll(id: UUID, job: UUID) -> ReadJob:
        return present(queries.read(job, check_source=id))

    @router.post("/jobs/{job}/cancel")
    def cancel(id: UUID, job: UUID) -> ReadJob:
        return present(queries.cancel(job, check_source=id))

    return router

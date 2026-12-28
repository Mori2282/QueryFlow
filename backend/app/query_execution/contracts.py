from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
    model_validator,
)

from app.connectors.domain import ProbeCode
from app.query_execution.admission import PublicationRef
from app.sql_guard.contracts import UsedRelation, ValidationResult

MAX_RESULTS = 8
MAX_RESULT_BYTES = 512 * 1024
MAX_QUERY_FRAME = 128 * 1024

Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Cell = str | StrictInt | StrictFloat | None


class ExecutionModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class QueryLimits(ExecutionModel):
    timeout_seconds: Annotated[StrictInt, Field(ge=1, le=30)] = 15
    connection_timeout_seconds: Annotated[StrictInt, Field(ge=1, le=10)] = 5
    rows: Annotated[StrictInt, Field(ge=1, le=1000)] = 1000
    result_bytes: Annotated[StrictInt, Field(ge=256, le=MAX_RESULT_BYTES)] = (
        MAX_RESULT_BYTES
    )


class QueryPreview(ExecutionModel):
    validation: ValidationResult
    canonical_sql: str | None = Field(repr=False)
    parameters: tuple[()] = ()
    limits: QueryLimits
    expires_in_seconds: int


class QueryConfirmation(ExecutionModel):
    validation_id: UUID
    source_id: UUID
    query_version: Digest
    canonical_version: Digest
    parameters: tuple[()] = ()
    consent: StrictBool


class QueryCode(StrEnum):
    CONFIRMATION_REQUIRED = "confirmation_required"
    PREVIEW_EXPIRED = "preview_expired"
    UNSUPPORTED_SOURCE = "unsupported_source"
    STALE_SCOPE = "stale_scope"
    BUSY = "busy"
    CLOSED = "closed"
    QUERY_FAILED = "query_failed"
    RESULT_UNSUPPORTED = "result_unsupported"


class QueryFailure(Exception):
    def __init__(self, code: QueryCode) -> None:
        super().__init__(code)
        self.code = code


class QueryResult(ExecutionModel):
    model_config = ConfigDict(revalidate_instances="always", hide_input_in_errors=True)

    code: ProbeCode | QueryCode
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[Cell, ...], ...] = Field(default=(), repr=False, max_length=1000)
    truncated: StrictBool = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.code != ProbeCode.OK:
            if self.columns or self.rows or self.truncated:
                raise ValueError("Failed queries cannot return data")
        elif not self.columns or any(
            len(row) != len(self.columns) for row in self.rows
        ):
            raise ValueError("Invalid result shape")
        return self

    @classmethod
    def checked(cls, reply: object, limits: QueryLimits) -> Self:
        # Revalidate even a prebuilt model: model_copy(update=...) skips validation.
        result = cls.model_validate(reply)
        if (
            len(result.rows) > limits.rows
            or len(result.model_dump_json().encode("utf-8")) > limits.result_bytes
        ):
            raise ValueError("Result exceeds confirmed limits")
        return result


class QueryJob(ExecutionModel):
    id: UUID
    result: QueryResult | None = None


class VerifiedQuery(ExecutionModel):
    publication: PublicationRef | None = Field(default=None, repr=False)
    sql: Annotated[str, StringConstraints(min_length=1, max_length=16 * 1024)] = Field(
        repr=False
    )
    canonical_version: Digest
    evidence: Digest = Field(repr=False)
    parameters: tuple[()] = ()
    objects: Annotated[tuple[UsedRelation, ...], Field(max_length=64)]
    limits: QueryLimits

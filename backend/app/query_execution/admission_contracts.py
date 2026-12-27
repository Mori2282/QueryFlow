"""SQL Server admission v1. Parsing a document does not establish trust."""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

from app.connections.domain import canonical_host

MAX_DOCUMENT_BYTES = 8192
DEFAULT_LIFETIME = timedelta(days=1)
MAX_LIFETIME = timedelta(days=7)


class AdmissionDenied(Exception):
    """Uniform failure at the admission boundary, without the input document."""

    def __init__(self) -> None:
        super().__init__("admission_denied")


def validity_end(
    issued_at: datetime, lifetime: timedelta = DEFAULT_LIFETIME
) -> datetime:
    """Calculate once at issue time. Readers always require an explicit expiry."""
    if (
        issued_at.tzinfo is not UTC
        or issued_at.microsecond
        or lifetime.microseconds
        or not timedelta(0) < lifetime <= MAX_LIFETIME
    ):
        raise ValueError("Invalid validity period")
    return issued_at + lifetime


def _utc(value: object) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
    ):
        raise ValueError("UTC timestamp required")
    return datetime.fromisoformat(value)


def _uuid(value: object) -> UUID:
    if not isinstance(value, str):
        raise ValueError("UUID string required")
    parsed = UUID(value)
    if not parsed.int or str(parsed) != value:
        raise ValueError("Canonical nonzero UUID required")
    return parsed


Instant = Annotated[datetime, BeforeValidator(_utc)]
Guid = Annotated[UUID, BeforeValidator(_uuid)]
Version = Annotated[int, Field(ge=1, le=1)]
Generation = Annotated[int, Field(ge=1, le=2**63 - 1)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]


class _Contract(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        strict=True,
        extra="forbid",
        alias_generator=to_camel,
        serialize_by_alias=True,
        hide_input_in_errors=True,
    )


class InventoryBinding(_Contract):
    """Exact endpoint and reader plus the v1 inventory of the approved object."""

    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    database: Name
    schema_name: Name = Field(alias="schema")
    table: Name
    server_name: str = Field(
        max_length=128, pattern=r"^[A-Za-z0-9_-]+(\\[A-Za-z0-9_]+)?$"
    )
    database_guid: Guid
    reader_sid: str = Field(repr=False)
    database_user: Name
    inventory_sha256: Digest = Field(repr=False)

    @field_validator("host")
    @classmethod
    def canonical_endpoint(cls, value: str) -> str:
        if value != canonical_host(value) or value.endswith("."):
            raise ValueError("Noncanonical endpoint")
        return value

    @field_validator("reader_sid")
    @classmethod
    def account_sid(cls, value: str) -> str:
        # Only a canonical local/domain Windows account SID for this pilot.
        if not re.fullmatch(r"S-1-5-21(?:-(?:0|[1-9][0-9]{0,9})){4}", value):
            raise ValueError("Invalid account SID")
        parts = [int(n) for n in value.split("-")[4:]]
        if not parts[-1] or max(parts) >= 2**32:
            raise ValueError("Invalid account SID")
        return value


class _Publication(_Contract):
    format_version: Version
    policy_version: Version
    generation: Generation
    publication_id: Guid

    @field_validator("publication_id")
    @classmethod
    def random_id(cls, value: UUID) -> UUID:
        if value.version != 4:
            raise ValueError("Expected UUIDv4")
        return value


class ActiveAdmission(_Publication, InventoryBinding):
    state: Literal["active"]
    issued_at: Instant
    not_before: Instant
    expires_at: Instant

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        if not self.issued_at <= self.not_before < self.expires_at:
            raise ValueError("Invalid admission interval")
        if self.expires_at - self.issued_at > MAX_LIFETIME:
            raise ValueError("Admission lifetime exceeded")
        return self


class Revocation(_Publication):
    # publicationId identifies the retired active document, not a new grant.
    state: Literal["revoked"]
    revoked_at: Instant


type Document = ActiveAdmission | Revocation
_ADMISSION = TypeAdapter(Annotated[Document, Field(discriminator="state")])


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field")
    return fields


def parse_document(raw: bytes) -> Document:
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_DOCUMENT_BYTES:
        raise AdmissionDenied
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        return _ADMISSION.validate_python(data)
    except (ValueError, RecursionError, OverflowError):
        pass
    # Do not expose a chained parser error with potentially sensitive values.
    raise AdmissionDenied


def check_successor(previous: bytes, proposed: bytes) -> None:
    """Validate adjacent records only. Durability and the DBA journal belong to B."""
    old, new = parse_document(previous), parse_document(proposed)
    if new.generation <= old.generation:
        raise AdmissionDenied
    if isinstance(new, Revocation):
        if (
            not isinstance(old, ActiveAdmission)
            or new.publication_id != old.publication_id
            or new.revoked_at < old.issued_at
        ):
            raise AdmissionDenied
    else:
        last = old.revoked_at if isinstance(old, Revocation) else old.issued_at
        if new.publication_id == old.publication_id or new.issued_at < last:
            raise AdmissionDenied

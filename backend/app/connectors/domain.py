from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from time import monotonic
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.connections.domain import Authentication, ConnectionKind, ProfileSettings
from app.connectors.metadata import SchemaMetadata
from app.query_execution.admission_contracts import InventoryBinding


class ProbeCode(StrEnum):
    OK = "ok"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    DRIVER_MISSING = "driver_missing"
    PASSWORD_REQUIRED = "password_required"
    DNS_FAILED = "dns_failed"
    SERVER_UNAVAILABLE = "server_unavailable"
    AUTH_FAILED = "auth_failed"
    DATABASE_NOT_FOUND = "database_not_found"
    PERMISSION_DENIED = "permission_denied"
    TLS_ERROR = "tls_error"
    FILE_MISSING = "file_missing"
    FILE_CHANGED = "file_changed"
    FILE_INVALID = "file_invalid"
    FILE_UNAVAILABLE = "file_unavailable"
    FILE_RESELECT = "file_reselect"
    CREDENTIAL_STORE_UNAVAILABLE = "credential_store_unavailable"
    INCOMPATIBLE = "incompatible"
    INTERNAL_ERROR = "internal_error"


class ProbeResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: ProbeCode
    elapsed_ms: int


class IntrospectionResult(ProbeResult):
    sqlserver_binding: InventoryBinding | None = Field(default=None, repr=False)
    metadata: SchemaMetadata | None
    execution_evidence: str | None = Field(default=None, repr=False)


class ConnectorManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ConnectionKind
    authentication: tuple[Authentication, ...]
    dependencies: tuple[str, ...]
    test_connection: bool = True
    cancellable: bool = True


@dataclass(frozen=True)
class ProbeInput:
    settings: ProfileSettings
    path: Path | None = field(default=None, repr=False)
    identity: str | None = field(default=None, repr=False)
    password: SecretStr | None = field(default=None, repr=False)


class ProbeFailure(Exception):
    def __init__(self, code: ProbeCode) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Deadline:
    expires: float
    cancelled: Callable[[], bool]

    def remaining(self) -> float:
        if self.cancelled():
            raise ProbeFailure(ProbeCode.CANCELLED)
        remaining = self.expires - monotonic()
        if remaining <= 0:
            raise ProbeFailure(ProbeCode.TIMEOUT)
        return remaining


class DataSourceConnector(Protocol):
    @property
    def manifest(self) -> ConnectorManifest: ...

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        """Check access using fixed read-only operations and release owned resources."""
        ...

    def introspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> SchemaMetadata: ...


class ConnectorRegistry:
    def __init__(self, connectors: Iterable[DataSourceConnector]) -> None:
        self._by_kind: dict[ConnectionKind, DataSourceConnector] = {}
        for connector in connectors:
            kind = connector.manifest.kind
            if kind in self._by_kind:
                raise ValueError(f"Duplicate connector: {kind}")
            self._by_kind[kind] = connector

    def _connector(self, target: ProbeInput) -> DataSourceConnector:
        connector = self._by_kind.get(target.settings.kind)
        if connector is None:
            raise ProbeFailure(ProbeCode.DRIVER_MISSING)
        if target.settings.auth not in connector.manifest.authentication:
            raise ProbeFailure(ProbeCode.INCOMPATIBLE)
        return connector

    def introspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> IntrospectionResult:
        start = monotonic()
        metadata = None
        try:
            deadline.remaining()
            structure = self._connector(target).introspect(target, schema, deadline)
            deadline.remaining()
            metadata = structure
            code = ProbeCode.OK
        except ProbeFailure as failure:
            code = failure.code
        except Exception:
            code = ProbeCode.INTERNAL_ERROR
        return IntrospectionResult(
            code=code, elapsed_ms=int((monotonic() - start) * 1000), metadata=metadata
        )

    def check(self, target: ProbeInput, deadline: Deadline) -> ProbeResult:
        start = monotonic()
        try:
            deadline.remaining()
            self._connector(target).check(target, deadline)
            deadline.remaining()
            code = ProbeCode.OK
        except ProbeFailure as failure:
            code = failure.code
        except Exception:
            # Driver messages may include credentials, certificate paths or a DSN.
            code = ProbeCode.INTERNAL_ERROR
        return ProbeResult(code=code, elapsed_ms=int((monotonic() - start) * 1000))

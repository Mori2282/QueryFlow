import math
import socket
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from importlib import import_module
from typing import Protocol, cast

from app.connections.domain import Authentication, ConnectionKind, TlsVerification
from app.connectors.domain import (
    ConnectorManifest,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)
from app.connectors.metadata import SchemaMetadata
from app.connectors.server_metadata import SQLSERVER_METADATA, Read, Rows, read_metadata
from app.connectors.sqlserver_policy import binding
from app.query_execution.admission_contracts import AdmissionDenied, InventoryBinding

DRIVER = "ODBC Driver 18 for SQL Server"
# ODBC reports Schannel HRESULTs even when its diagnostic text is localized.
UNTRUSTED_ROOT = "(-2146893019)"


class OdbcCursor(Protocol):
    description: tuple[tuple[object, ...], ...] | None

    def cancel(self) -> None: ...
    def nextset(self) -> bool | None: ...
    def execute(self, query: str, *parameters: object) -> object: ...
    def fetchone(self) -> object: ...
    def fetchall(self) -> Rows: ...
    def close(self) -> None: ...


class OdbcConnection(Protocol):
    timeout: int

    def cursor(self) -> OdbcCursor: ...
    def close(self) -> None: ...


class OdbcDriver(Protocol):
    Error: type[Exception]
    pooling: bool

    def drivers(self) -> list[str]: ...
    def connect(
        self, parameters: str, *, timeout: int, autocommit: bool
    ) -> OdbcConnection: ...


def odbc_value(value: str) -> str:
    # Avoid ambiguity at the first closing brace in SQLDriverConnect values.
    if "}" in value or "\0" in value:
        raise ProbeFailure(ProbeCode.INCOMPATIBLE)
    return "{" + value + "}"


def connection_string(target: ProbeInput) -> str:
    settings = target.settings
    assert settings.host and settings.database
    host = f"[{settings.host}]" if ":" in settings.host else settings.host
    endpoint = f"tcp:{host}"
    if settings.instance:
        endpoint += f"\\{settings.instance}"
    else:
        endpoint += f",{settings.port}"
    values = [
        ("Driver", DRIVER),
        ("Server", endpoint),
        ("Database", settings.database),
        ("Encrypt", "yes"),
        ("TrustServerCertificate", "no"),
        ("ConnectRetryCount", "0"),
        ("ApplicationIntent", "ReadOnly"),
    ]
    if settings.auth is Authentication.INTEGRATED:
        values.append(("Trusted_Connection", "yes"))
    else:
        if target.password is None:
            raise ProbeFailure(ProbeCode.PASSWORD_REQUIRED)
        assert settings.username
        values.extend(
            (("UID", settings.username), ("PWD", target.password.get_secret_value()))
        )
    return ";".join(f"{key}={odbc_value(value)}" for key, value in values)


def sqlserver_error(state: str, message: str) -> ProbeCode:
    diagnostic = message.casefold()
    if state in {"IM002", "IM003", "IM014"}:
        return ProbeCode.DRIVER_MISSING
    if "(4060)" in diagnostic or state == "3D000":
        return ProbeCode.DATABASE_NOT_FOUND
    if "(229)" in diagnostic or state == "42501":
        return ProbeCode.PERMISSION_DENIED
    if state == "28000" or "(18456)" in diagnostic:
        return ProbeCode.AUTH_FAILED
    if any(
        signal in diagnostic
        for signal in ("certificate", "ssl provider", "tls handshake", UNTRUSTED_ROOT)
    ):
        return ProbeCode.TLS_ERROR
    if state in {"HYT00", "HYT01"}:
        return ProbeCode.TIMEOUT
    return ProbeCode.SERVER_UNAVAILABLE


class SqlServerConnector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.SQL_SERVER,
        authentication=(Authentication.PASSWORD, Authentication.INTEGRATED),
        dependencies=("pyodbc", DRIVER),
    )

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        with (
            self._connection(target, deadline) as (connection, _),
            closing(connection.cursor()) as cursor,
        ):
            cursor.execute("SELECT 1")
            cursor.fetchone()

    def introspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> SchemaMetadata:
        return self.inspect(target, schema, deadline)[0]

    def inspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> tuple[SchemaMetadata, InventoryBinding | None]:
        with self._connection(target, deadline) as (connection, driver):
            with closing(connection.cursor()) as cursor:
                cursor.execute("BEGIN TRANSACTION")
            result = self.snapshot(connection, driver, target, schema, deadline)
            with closing(connection.cursor()) as cursor:
                cursor.execute("ROLLBACK TRANSACTION")
            return result

    @classmethod
    def snapshot(
        cls,
        connection: OdbcConnection,
        driver: OdbcDriver,
        target: ProbeInput,
        schema: str | None,
        deadline: Deadline,
    ) -> tuple[SchemaMetadata, InventoryBinding | None]:
        assert target.settings.database is not None

        read = cls.reader(connection, driver, deadline)
        metadata = read_metadata(
            read, SQLSERVER_METADATA, target.settings.database, schema, deadline
        )
        if (
            schema
            and not metadata.partial
            and target.settings.auth is Authentication.INTEGRATED
            and target.settings.tls is TlsVerification.FULL
            and target.settings.port
        ):
            try:
                return metadata, binding(read, metadata, target.settings.host or "")
            except (AdmissionDenied, ValueError):
                return metadata, None
            except ProbeFailure as failure:
                if failure.code in (ProbeCode.TIMEOUT, ProbeCode.CANCELLED):
                    raise
                # Schema Explorer still works where policy metadata is unavailable.
        return metadata, None

    @classmethod
    def reader(
        cls, connection: OdbcConnection, driver: OdbcDriver, deadline: Deadline
    ) -> Read:
        def read(query: str, values: tuple[object, ...]) -> Rows:
            deadline.remaining()
            try:
                with closing(connection.cursor()) as cursor:
                    cursor.execute(query, *values)
                    return cursor.fetchall()
            except driver.Error as error:
                raise ProbeFailure(cls._error_code(error, deadline)) from None

        return read

    @contextmanager
    def _connection(
        self, target: ProbeInput, deadline: Deadline
    ) -> Iterator[tuple[OdbcConnection, OdbcDriver]]:
        if sys.platform != "win32":
            raise ProbeFailure(ProbeCode.DRIVER_MISSING)
        try:
            pyodbc = cast(OdbcDriver, import_module("pyodbc"))
        except (ImportError, OSError):
            raise ProbeFailure(ProbeCode.DRIVER_MISSING) from None
        try:
            if DRIVER.casefold() not in {
                driver.casefold() for driver in pyodbc.drivers()
            }:
                raise ProbeFailure(ProbeCode.DRIVER_MISSING)
            settings = target.settings
            parameters = connection_string(target)
            try:
                socket.getaddrinfo(
                    settings.host, settings.port or 0, type=socket.SOCK_STREAM
                )
            except socket.gaierror:
                raise ProbeFailure(ProbeCode.DNS_FAILED) from None
            pyodbc.pooling = False
            with closing(
                pyodbc.connect(
                    parameters,
                    timeout=max(1, math.ceil(deadline.remaining())),
                    autocommit=True,
                )
            ) as connection:
                connection.timeout = max(1, math.ceil(deadline.remaining()))
                yield connection, pyodbc
        except pyodbc.Error as error:
            raise ProbeFailure(self._error_code(error, deadline)) from None

    @staticmethod
    def _error_code(error: Exception, deadline: Deadline) -> ProbeCode:
        deadline.remaining()
        state = error.args[0] if error.args else ""
        return sqlserver_error(str(state), str(error))

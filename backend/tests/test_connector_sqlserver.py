import socket
import sys
from importlib import import_module
from threading import Event
from time import monotonic

import pytest
from pydantic import SecretStr

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import (
    ConnectorRegistry,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)
from app.connectors.server_metadata import SQLSERVER_METADATA, Rows
from app.connectors.sqlserver import (
    DRIVER,
    SqlServerConnector,
    connection_string,
    sqlserver_error,
)
from app.connectors.worker import run_probe


def target(
    *, named: bool = False, integrated: bool = False, password: str = "fixture;value"
) -> ProbeInput:
    return ProbeInput(
        ProfileSettings(
            kind=ConnectionKind.SQL_SERVER,
            auth=Authentication.INTEGRATED if integrated else Authentication.PASSWORD,
            tls=TlsVerification.FULL,
            name="Fixture",
            timeout_seconds=5,
            host="127.0.0.1",
            port=None if named else 15433,
            instance="DEMO" if named else None,
            database="inventory",
            username=None if integrated else "reader",
        ),
        password=None if integrated else SecretStr(password),
    )


def test_odbc_dsn_uses_explicit_tcp_and_tls_with_source_specific_auth() -> None:
    named = connection_string(target(named=True, integrated=True))
    assert r"Server={tcp:127.0.0.1\DEMO}" in named
    assert "Trusted_Connection={yes}" in named and "PWD=" not in named
    explicit = connection_string(target())
    assert "Server={tcp:127.0.0.1,15433}" in explicit
    assert "PWD={fixture;value}" in explicit
    assert "Encrypt={yes};TrustServerCertificate={no}" in explicit
    with pytest.raises(ProbeFailure, match="incompatible"):
        connection_string(target(password="unrepresentable}value"))


@pytest.mark.parametrize(
    ("state", "message", "code"),
    [
        ("IM002", "", ProbeCode.DRIVER_MISSING),
        ("28000", "login failed", ProbeCode.AUTH_FAILED),
        ("28000", "cannot open database (4060)", ProbeCode.DATABASE_NOT_FOUND),
        ("08001", "SSL Provider: certificate not trusted", ProbeCode.TLS_ERROR),
        ("08001", "Неизвестный издатель (-2146893019)", ProbeCode.TLS_ERROR),
        ("HYT00", "", ProbeCode.TIMEOUT),
        ("08001", "", ProbeCode.SERVER_UNAVAILABLE),
    ],
)
def test_odbc_errors_map_without_diagnostics(
    state: str, message: str, code: ProbeCode
) -> None:
    assert sqlserver_error(state, message) is code


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ODBC")
def test_real_odbc_inventories_driver_without_assuming_a_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyodbc = import_module("pyodbc")

    actual = pyodbc.drivers()
    if DRIVER in actual:
        monkeypatch.setattr(pyodbc, "drivers", lambda: [])
    result = ConnectorRegistry([SqlServerConnector()]).check(
        target(), Deadline(monotonic() + 2, lambda: False)
    )
    assert result.code is ProbeCode.DRIVER_MISSING


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ODBC")
def test_real_odbc_reports_an_unavailable_loopback_server() -> None:
    if DRIVER not in import_module("pyodbc").drivers():
        pytest.skip("ODBC Driver 18 for SQL Server is not installed")
    with socket.socket() as reserved_port:
        reserved_port.bind(("127.0.0.1", 0))
        target_settings = target(integrated=True).settings.model_copy(
            update={"port": reserved_port.getsockname()[1], "timeout_seconds": 4}
        )
        result = run_probe(ProbeInput(target_settings), Event())
    assert result.code in {ProbeCode.TIMEOUT, ProbeCode.SERVER_UNAVAILABLE}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ODBC")
def test_sqlserver_introspects_selected_schema_and_keeps_partial_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver = import_module("pyodbc")
    queries = SQLSERVER_METADATA
    boundary: list[str] = []
    expected: dict[tuple[str, tuple[object, ...]], Rows] = {
        (queries.schemas, ()): [("sales",)],
        (queries.relations, ("sales",)): [
            (1, "orders", "table", "Synthetic", "standalone"),
            (2, "gone", "table", None, "unknown"),
        ],
        (queries.columns, (1,)): [
            ("id", "int", False, None, "stored"),
            ("derived", "int", False, None, "computed"),
            ("pending", "int", True, None, "unknown"),
        ],
        (queries.indexes, (1,)): [("PK_orders", True, True, False, False, "id")],
        (queries.foreign_keys, (1, "sales")): [],
    }

    class Cursor:
        rows: Rows

        def execute(self, query: str, *parameters: object) -> None:
            if query in ("BEGIN TRANSACTION", "ROLLBACK TRANSACTION"):
                boundary.append(query)
                return
            if (query, parameters) == (queries.columns, (2,)):
                raise driver.Error("42501", "synthetic permission failure")
            self.rows = expected[query, parameters]

        def fetchall(self) -> Rows:
            return self.rows

        def close(self) -> None:
            pass

    class Connection:
        timeout = 0

        def cursor(self) -> Cursor:
            return Cursor()

        def close(self) -> None:
            pass

    monkeypatch.setattr(driver, "pooling", False)
    monkeypatch.setattr(driver, "drivers", lambda: [DRIVER])
    monkeypatch.setattr(driver, "connect", lambda *args, **kwargs: Connection())
    target_registry = ConnectorRegistry([SqlServerConnector()])
    result = target_registry.introspect(
        target(integrated=True), "sales", Deadline(monotonic() + 2, lambda: False)
    )
    assert result.code is ProbeCode.OK
    assert result.metadata is not None and result.metadata.partial
    assert boundary == ["BEGIN TRANSACTION", "ROLLBACK TRANSACTION"]
    assert result.execution_evidence is None
    (orders,) = result.metadata.relations
    assert orders.primary_key and orders.primary_key.columns == ("id",)
    assert orders.comment == "Synthetic"
    assert orders.dependency == "standalone"
    assert [column.origin for column in orders.columns] == [
        "stored",
        "computed",
        "unknown",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ODBC")
def test_adapter_executes_only_fixed_probe_and_closes_cursor_and_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyodbc = import_module("pyodbc")

    events: list[str] = []

    class Cursor:
        def execute(self, query: str) -> None:
            events.append(query)

        def fetchone(self) -> None:
            events.append("fetch")

        def close(self) -> None:
            events.append("cursor closed")

    class Connection:
        timeout = 0

        def cursor(self) -> Cursor:
            return Cursor()

        def close(self) -> None:
            events.append("connection closed")

    monkeypatch.setattr(pyodbc, "pooling", False)
    monkeypatch.setattr(pyodbc, "drivers", lambda: [DRIVER])
    monkeypatch.setattr(pyodbc, "connect", lambda *args, **kwargs: Connection())
    result = ConnectorRegistry([SqlServerConnector()]).check(
        target(), Deadline(monotonic() + 2, lambda: False)
    )
    assert result.code is ProbeCode.OK
    assert events == ["SELECT 1", "fetch", "cursor closed", "connection closed"]

import os
import socket
from threading import Event, Thread
from time import monotonic, sleep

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
from app.connectors.metadata import ColumnOrigin, RelationDependency
from app.connectors.postgres import (
    PostgresConnector,
    _connect,
    _resolve,
    postgres_error,
)
from app.connectors.worker import run_introspection


def check(
    port: int,
    *,
    host: str = "localhost",
    database: str = "qf_fixture",
    password: str | None = "fixture-reader",
    tls: TlsVerification = TlsVerification.FULL,
) -> ProbeCode:
    settings = ProfileSettings(
        kind=ConnectionKind.POSTGRESQL,
        name="Fixture",
        timeout_seconds=5,
        auth=Authentication.PASSWORD,
        tls=tls,
        host=host,
        port=port,
        database=database,
        username="qf_reader",
    )
    return (
        ConnectorRegistry([PostgresConnector()])
        .check(
            ProbeInput(
                settings, password=SecretStr(password) if password is not None else None
            ),
            Deadline(monotonic() + 5, lambda: False),
        )
        .code
    )


@pytest.mark.parametrize(
    ("state", "diagnostic", "expected"),
    [
        ("28P01", "", ProbeCode.AUTH_FAILED),
        ("3D000", "", ProbeCode.DATABASE_NOT_FOUND),
        ("42501", "", ProbeCode.PERMISSION_DENIED),
        (None, "certificate name mismatch", ProbeCode.TLS_ERROR),
        (None, "connection timed out", ProbeCode.TIMEOUT),
    ],
)
def test_postgres_diagnostics_are_typed(
    state: str | None, diagnostic: str, expected: ProbeCode
) -> None:
    assert postgres_error(state, diagnostic) is expected


def test_postgres_refused_loopback_and_missing_secret() -> None:
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
        assert (
            check(port, host="127.0.0.1", password=None) is ProbeCode.PASSWORD_REQUIRED
        )
        assert check(port, host="127.0.0.1") is ProbeCode.SERVER_UNAVAILABLE


@pytest.mark.parametrize("cancel", [True, False])
def test_slow_resolution_is_bounded(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    release, finished, started = Event(), Event(), Event()

    def blocked(*args: object, **kwargs: object) -> None:
        started.set()
        release.wait(3)
        finished.set()
        raise socket.gaierror

    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    begin = monotonic()
    try:
        deadline = Deadline(
            begin + (2 if cancel else 0.2), lambda: cancel and started.is_set()
        )
        with pytest.raises(ProbeFailure) as failure:
            _resolve("localhost", 5432, deadline)
        assert failure.value.code == (
            ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT
        )
        assert started.is_set() and not finished.is_set() and monotonic() - begin < 1
    finally:
        release.set()
        assert finished.wait(1)


def test_next_address_replaces_socket_without_restarting_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from psycopg import pq

    now = 0.0
    sockets: list[int] = []

    class Attempt:
        socket = 101
        status = pq.ConnStatus.STARTED
        closed = False

        def connect_poll(self) -> int:
            self.socket = 202
            return pq.PollingStatus.READING

        def finish(self) -> None:
            self.closed = True

    attempt = Attempt()

    class Driver:
        @staticmethod
        def connect_start(conninfo: bytes) -> Attempt:
            return attempt

    def wait(
        read: list[int], write: list[int], errors: list[int], delay: float
    ) -> tuple[list[int], list[int], list[int]]:
        nonlocal now
        sockets.extend(read + write)
        now += delay
        return [], write if now >= 0.6 else [], []

    monkeypatch.setattr(pq, "PGconn", Driver)
    monkeypatch.setattr("app.connectors.domain.monotonic", lambda: now)
    monkeypatch.setattr("app.connectors.postgres.select.select", wait)
    with pytest.raises(ProbeFailure) as failure:
        _connect("hostaddr=127.0.0.1,::1", Deadline(1, lambda: False))
    assert failure.value.code == ProbeCode.TIMEOUT
    assert set(sockets) == {101, 202} and attempt.closed
    assert now == pytest.approx(1.0)


@pytest.mark.parametrize("cancel", [True, False])
def test_open_budget_includes_dns_and_closes_silent_socket(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    accepted, closed = Event(), Event()
    resolve = socket.getaddrinfo

    def delayed(*args: object, **kwargs: object) -> object:
        sleep(0.35)
        return resolve("127.0.0.1", port, type=socket.SOCK_STREAM)

    def silent() -> None:
        with listener.accept()[0] as client:
            client.settimeout(4)
            accepted.set()
            while client.recv(256):
                pass
            closed.set()

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen(1)
        listener.settimeout(4)
        thread = Thread(target=silent, daemon=True)
        thread.start()
        monkeypatch.setattr(socket, "getaddrinfo", delayed)
        target = ProbeInput(
            ProfileSettings(
                kind=ConnectionKind.POSTGRESQL,
                name="Synthetic",
                timeout_seconds=5,
                auth=Authentication.PASSWORD,
                tls=TlsVerification.FULL,
                host="localhost",
                port=port,
                database="qf_fixture",
                username="qf_reader",
            ),
            password=SecretStr("fixture-reader"),
        )
        begin = monotonic()
        deadline = Deadline(
            begin + (3 if cancel else 1), lambda: cancel and accepted.is_set()
        )
        with pytest.raises(ProbeFailure) as failure:
            PostgresConnector().check(target, deadline)
        elapsed = monotonic() - begin
        assert failure.value.code == (
            ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT
        )
        thread.join(1)
        assert closed.is_set() and not thread.is_alive()
        if cancel:
            assert elapsed < 1
        else:
            assert 0.95 <= elapsed < 1.25


@pytest.mark.skipif(
    not os.environ.get("QUERYFLOW_TEST_POSTGRES_PORT"),
    reason="Isolated TLS PostgreSQL fixture",
)
def test_postgres_with_a_real_isolated_tls_server() -> None:
    port = int(os.environ["QUERYFLOW_TEST_POSTGRES_PORT"])
    assert check(port) is ProbeCode.OK
    assert check(port, password="invalid-fixture") is ProbeCode.AUTH_FAILED
    assert check(port, database="absent_fixture") is ProbeCode.DATABASE_NOT_FOUND
    assert check(port, database="qf_denied") is ProbeCode.PERMISSION_DENIED
    assert check(port, host="127.0.0.1") is ProbeCode.TLS_ERROR
    assert check(port, host="127.0.0.1", tls=TlsVerification.CA) is ProbeCode.OK


@pytest.mark.skipif(
    not os.environ.get("QUERYFLOW_TEST_POSTGRES_PORT"),
    reason="Isolated TLS PostgreSQL fixture",
)
def test_introspection_respects_postgres_select_and_schema_permissions() -> None:
    target = ProbeInput(
        ProfileSettings(
            kind=ConnectionKind.POSTGRESQL,
            name="Fixture",
            timeout_seconds=8,
            auth=Authentication.PASSWORD,
            tls=TlsVerification.FULL,
            host="localhost",
            port=int(os.environ["QUERYFLOW_TEST_POSTGRES_PORT"]),
            database="qf_fixture",
            username="qf_reader",
        ),
        password=SecretStr("fixture-reader"),
    )
    schemas = run_introspection(target, None, Event())
    assert schemas.metadata is not None and not schemas.metadata.relations
    assert (
        "inventory" in schemas.metadata.schemas
        and "restricted" not in schemas.metadata.schemas
    )
    result = run_introspection(target, "inventory", Event())
    assert result.code is ProbeCode.OK
    assert result.execution_evidence is None  # No DBA barrier on qf_fixture.
    assert result.metadata is not None and not result.metadata.partial
    relations = {row.name: row for row in result.metadata.relations}
    assert set(relations) == {"parent", "child", "child_view"}
    assert relations["child_view"].kind == "view"
    assert {column.name for column in relations["child"].columns} == {"id", "parent_id"}
    assert relations["child"].foreign_keys[0].target == "parent"
    assert relations["child"].indexes[0].columns == ("parent_id",)
    assert relations["parent"].columns[1].comment == "Synthetic label"
    assert relations["parent"].unique_keys[0].columns == ("label",)
    assert (
        run_introspection(target, "restricted", Event()).code
        is ProbeCode.PERMISSION_DENIED
    )

    shapes = run_introspection(target, "audit_shapes", Event())
    assert shapes.code is ProbeCode.OK
    assert shapes.metadata is not None and not shapes.metadata.partial
    tables = {row.name: row for row in shapes.metadata.relations}
    assert set(tables) == {"plain", "grouped", "segment", "root"}
    assert tables["plain"].dependency is RelationDependency.STANDALONE
    assert tables["segment"].dependency is RelationDependency.STANDALONE
    assert tables["grouped"].dependency is RelationDependency.INDIRECT
    assert tables["root"].dependency is RelationDependency.INDIRECT
    assert [column.origin for column in tables["plain"].columns] == [
        ColumnOrigin.STORED,
        ColumnOrigin.COMPUTED,
    ]

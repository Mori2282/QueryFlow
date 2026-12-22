import os
import socket
from time import monotonic

import pytest
from pydantic import SecretStr

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import ConnectorRegistry, Deadline, ProbeCode, ProbeInput
from app.connectors.postgres import PostgresConnector, postgres_error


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

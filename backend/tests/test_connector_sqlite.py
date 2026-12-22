import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from time import monotonic

import pytest

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connections.service import verify_sqlite
from app.connectors.domain import ConnectorRegistry, Deadline, ProbeCode, ProbeInput
from app.connectors.sqlite import SqliteConnector

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows handle policy")
SETTINGS = ProfileSettings(
    kind=ConnectionKind.SQLITE,
    name="Fixture",
    timeout_seconds=5,
    auth=Authentication.NONE,
    tls=TlsVerification.NONE,
)


def create_database(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE sample (id INTEGER)")
        connection.execute("INSERT INTO sample VALUES (42)")


def probe(path: Path, identity: str | None) -> ProbeCode:
    return (
        ConnectorRegistry([SqliteConnector()])
        .check(
            ProbeInput(SETTINGS, path, identity),
            Deadline(monotonic() + 5, lambda: False),
        )
        .code
    )


def test_readonly_connection_preserves_bytes_and_does_not_create_sidecars(
    tmp_path: Path,
) -> None:
    path = tmp_path / "source #1.sqlite"
    create_database(path)
    _, identity = verify_sqlite(path)
    before = path.read_bytes()
    assert probe(path, identity) is ProbeCode.OK
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_missing_changed_and_missing_identity_are_distinct(tmp_path: Path) -> None:
    path = tmp_path / "source.sqlite"
    create_database(path)
    _, identity = verify_sqlite(path)
    assert probe(path, None) is ProbeCode.FILE_RESELECT
    path.rename(tmp_path / "moved.sqlite")
    assert probe(path, identity) is ProbeCode.FILE_MISSING
    assert not path.exists()
    create_database(path)
    assert probe(path, identity) is ProbeCode.FILE_CHANGED
    _, identity = verify_sqlite(path)
    path.write_bytes(b"corrupt")
    assert probe(path, identity) is ProbeCode.FILE_INVALID


def test_database_with_uncheckpointed_journal_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "source.sqlite"
    create_database(path)
    _, identity = verify_sqlite(path)
    journal = tmp_path / "source.sqlite-wal"
    journal.write_bytes(b"fixture")
    assert probe(path, identity) is ProbeCode.FILE_UNAVAILABLE
    assert journal.read_bytes() == b"fixture"


def test_authorizer_denies_attach_extension_and_writes() -> None:
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.set_authorizer(SqliteConnector._authorize)
        for statement in (
            "ATTACH DATABASE ':memory:' AS other",
            "SELECT load_extension('unavailable')",
            "CREATE TABLE example (id INTEGER)",
        ):
            with pytest.raises(
                sqlite3.DatabaseError, match="not authorized|prohibited"
            ):
                connection.execute(statement)

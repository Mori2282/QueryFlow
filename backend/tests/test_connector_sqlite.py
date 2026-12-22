import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from threading import Event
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
from app.connectors.worker import run_introspection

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


def test_metadata_worker_preserves_file_and_resolves_links(tmp_path: Path) -> None:
    path = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE "Родитель" (id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE);
            CREATE TABLE "it's-child" (id INTEGER, parent_id INTEGER REFERENCES "Родитель");
            CREATE INDEX child_parent ON "it's-child" (parent_id) WHERE parent_id IS NOT NULL;
            CREATE VIEW counts AS SELECT count(*) AS total FROM "it's-child";
        """)
    _, identity = verify_sqlite(path)
    original = path.read_bytes()
    request = ProbeInput(SETTINGS, path, identity)
    result = run_introspection(request, "main", Event())
    assert result.code is ProbeCode.OK
    assert result.metadata is not None
    objects = {row.name: row for row in result.metadata.relations}
    assert objects["counts"].kind == "view"
    parent = objects["Родитель"]
    assert parent.primary_key and parent.primary_key.columns == ("id",)
    assert parent.unique_keys[0].columns == ("label",)
    assert not parent.columns[1].nullable
    child = objects["it's-child"]
    assert child.foreign_keys[0].target_columns == ("id",)
    assert child.foreign_keys[0].target == "Родитель"
    assert child.indexes[0].partial
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    assert (
        run_introspection(request, "other", Event()).code is ProbeCode.PERMISSION_DENIED
    )
    cancelled = Event()
    cancelled.set()
    assert run_introspection(request, "main", cancelled).code is ProbeCode.CANCELLED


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

"""Operator-run QA only. No administration code is shipped in either application."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pyodbc  # type: ignore[import-not-found]

from app.catalog import CatalogSelection, CatalogSnapshot, CatalogState, CatalogStatus
from app.connections.domain import ConnectionKind
from app.connectors.domain import Deadline
from app.connectors.server_metadata import SQLSERVER_METADATA, read_metadata
from app.connectors.sqlserver_policy import inventory
from app.sql_guard.service import SqlGuard

if TYPE_CHECKING or not __package__:
    from sqlserver_reader_qa import LONG, check, signal, wait_signal
else:
    from tests.sqlserver_reader_qa import LONG, check, signal, wait_signal

ROOT = Path(__file__).resolve().parents[2]
DSN = (
    "Driver={ODBC Driver 18 for SQL Server};Server=tcp:127.0.0.1,14330;"
    "Database=QueryFlowTest;Trusted_Connection=yes;Encrypt=yes;"
    "TrustServerCertificate=no;ConnectRetryCount=0"
)
READER = r"""SELECT sid FROM sys.database_principals WHERE name='qf_reader' AND type='U'
AND SUSER_SNAME(sid)=CONVERT(sysname,SERVERPROPERTY('MachineName'))+N'\QueryFlowQaReader'"""
ACTIVE = f"""
SELECT r.session_id,CONVERT(char(36),r.connection_id),r.transaction_id,r.cpu_time
FROM sys.dm_exec_requests r
JOIN sys.dm_exec_sessions s ON r.session_id=s.session_id
JOIN sys.dm_exec_connections c ON c.connection_id=r.connection_id
CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) t
WHERE r.database_id=DB_ID() AND s.database_id=DB_ID()
  AND s.security_id=({READER}) AND s.original_security_id=s.security_id
  AND c.encrypt_option='TRUE' AND c.local_tcp_port=14330
  AND s.open_transaction_count>0 AND r.transaction_id>0
  AND HASHBYTES('SHA2_256',t.text)=?
"""
GONE = f"""
SELECT CASE WHEN
 NOT EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE session_id=? AND original_security_id=({READER}))
 AND NOT EXISTS (SELECT 1 FROM sys.dm_exec_connections WHERE connection_id=CONVERT(uniqueidentifier,?))
 AND NOT EXISTS (SELECT 1 FROM sys.dm_exec_requests WHERE database_id=DB_ID() AND transaction_id=?)
 AND NOT EXISTS (SELECT 1 FROM sys.dm_tran_active_transactions WHERE transaction_id=?)
 THEN 1 ELSE 0 END
"""
PHYSICAL = """
SELECT t.object_id,p.partition_id,p.hobt_id FROM sys.tables t
JOIN sys.partitions p ON p.object_id=t.object_id
WHERE t.object_id=OBJECT_ID(N'qf_fixture.sample',N'U') AND p.index_id=1
"""
GRANTS = f"""
SELECT permission_name FROM sys.database_permissions
WHERE grantee_principal_id=USER_ID('qf_reader') AND state='G' AND
((class=0 AND permission_name IN ('CONNECT','VIEW DEFINITION')) OR
 (class=1 AND permission_name='SELECT' AND major_id=OBJECT_ID('qf_fixture.sample') AND minor_id=0))
AND EXISTS ({READER})
"""


@contextmanager
def session() -> Iterator[pyodbc.Connection]:
    db = pyodbc.connect(DSN, timeout=5, autocommit=True)
    try:
        db.timeout = 6
        row = db.execute("""SELECT CONVERT(sysname,SERVERPROPERTY('InstanceName')),DB_NAME(),
               CONVERT(int,CONNECTIONPROPERTY('local_tcp_port')),IS_SRVROLEMEMBER('sysadmin'),
               CONVERT(varchar(16),DATABASEPROPERTYEX(DB_NAME(),'Updateability'))""").fetchone()
        check(
            tuple(row) == ("QUERYFLOW_QA", "QueryFlowTest", 14330, 1, "READ_ONLY"),
            "QA target",
        )
        yield db
    finally:
        db.close()


class Captured:
    def __init__(self, snapshot: CatalogSnapshot):
        self.state = CatalogState(
            operation_id=uuid4(), status=CatalogStatus.READY, snapshot=snapshot
        )

    def read(self, source: UUID) -> CatalogState:
        return self.state


def baseline(db: pyodbc.Connection) -> tuple[str, bytes, tuple[int, ...]]:
    db.execute("BEGIN TRANSACTION").close()
    try:

        def read(sql: str, params: tuple[object, ...]) -> list[tuple[Any, ...]]:
            return [tuple(row) for row in db.execute(sql, *params).fetchall()]

        meta = read_metadata(
            read,
            SQLSERVER_METADATA,
            "QueryFlowTest",
            "qf_fixture",
            Deadline(monotonic() + 12, lambda: False),
        )
        pin = inventory(read, meta, "qf_reader")
        if (
            not pin
            or db.execute("SELECT COUNT(*) FROM sys.plan_guides").fetchval() != 0
        ):
            raise RuntimeError("unapproved inventory")
        source = uuid4()
        snapshot = CatalogSnapshot(
            source_id=source,
            profile_revision=1,
            dialect=ConnectionKind.SQL_SERVER,
            version=uuid4(),
            scope_revision=uuid4(),
            refreshed_at=datetime.now(UTC),
            metadata=meta,
            selection=(CatalogSelection(relation="sample", columns=("id", "amount")),),
        )
        sql = SqlGuard(Captured(snapshot)).validate(source, LONG).canonical_sql
        if not sql:
            raise RuntimeError("Guard rejected fixture")
        (physical,) = read(PHYSICAL, ())
        return pin, sha256(sql.encode("utf-16le")).digest(), physical
    finally:
        db.execute("IF @@TRANCOUNT>0 ROLLBACK TRANSACTION").close()


def observe(
    db: pyodbc.Connection, directory: Path, digest: bytes, cancel: bool
) -> dict[str, int]:
    label = "cancelled" if cancel else "timeout"
    end = monotonic() + (600 if cancel else 30)
    key = None
    started = 0.0
    cpu = 0
    while monotonic() < end:
        if (directory / "reader-result.json").exists():
            raise RuntimeError("reader exited before observation")
        matches = db.execute(ACTIVE, digest).fetchall()
        if matches:
            (row,) = matches
            if key is None:
                key = tuple(row[:3])
                started = monotonic()
                cpu = row[3]
            check(key == tuple(row[:3]), "request changed")
            if row[3] > cpu and monotonic() - started > 0.15:
                break
        elif key is not None:
            raise RuntimeError("lost live request")
        sleep(0.06 if key or not cancel else 0.2)
    else:
        raise RuntimeError("no matching active reader request")
    assert key
    if cancel:
        signal(directory, "cancel.active")
        wait_signal(directory, "cancel.requested", 3)
    checkpoint = monotonic()
    end = checkpoint + (2 if cancel else 7)
    while monotonic() < end:
        if db.execute(GONE, *key, key[2]).fetchval() == 1:
            check(monotonic() <= end, "late cleanup")
            break
        sleep(0.04)
    else:
        raise RuntimeError("reader session or transaction still present")
    gone = monotonic()
    elapsed = int((gone - started) * 1000)
    check(cancel or elapsed >= 1000, "short timeout observation")
    wait_signal(directory, label + ".client", 5)
    check(db.execute(GONE, *key, key[2]).fetchval() == 1, "reader still present")
    signal(directory, label + ".gone")
    return {"observed_ms": elapsed, "after_signal_ms": int((gone - checkpoint) * 1000)}


def change(statement: str, expected: set[str]) -> None:
    with session() as db:
        check(
            db.execute("""SELECT COUNT(*) FROM sys.dm_exec_sessions
             WHERE is_user_process=1 AND database_id=DB_ID() AND session_id<>@@SPID""").fetchval()
            == 0,
            "other QA sessions",
        )
        db.execute("USE [master]").close()
        try:
            db.execute(
                "ALTER DATABASE [QueryFlowTest] SET READ_WRITE WITH NO_WAIT"
            ).close()
            db.execute("USE [QueryFlowTest]").close()
            db.execute("BEGIN TRANSACTION").close()
            try:
                db.execute(statement).close()
                check(
                    {row[0] for row in db.execute(GRANTS)} == expected, "grant change"
                )
                db.execute("COMMIT TRANSACTION").close()
            finally:
                db.execute("IF @@TRANCOUNT>0 ROLLBACK TRANSACTION").close()
        finally:
            db.execute("USE [master]").close()
            if (
                db.execute(
                    "SELECT DATABASEPROPERTYEX('QueryFlowTest','Updateability')"
                ).fetchval()
                == "READ_WRITE"
            ):
                db.execute(
                    "ALTER DATABASE [QueryFlowTest] SET READ_ONLY WITH NO_WAIT"
                ).close()


def maintenance(directory: Path, original: tuple[str, bytes, tuple[int, ...]]) -> None:
    expected = {"CONNECT", "VIEW DEFINITION", "SELECT"}
    wait_signal(directory, "permission.ready")
    with session() as db:
        check(baseline(db) == original, "initial identity")
    try:
        change(
            "REVOKE VIEW DEFINITION FROM [qf_reader]", expected - {"VIEW DEFINITION"}
        )
        with session() as db:
            check(
                {row[0] for row in db.execute(GRANTS)}
                == expected - {"VIEW DEFINITION"},
                "revocation",
            )
            check(
                tuple(db.execute(PHYSICAL).fetchone()) == original[2],
                "permission test changed storage",
            )
        signal(directory, "permission.changed")
        wait_signal(directory, "permission.denied")
    finally:
        with session() as db:
            grants = {row[0] for row in db.execute(GRANTS)}
        if grants == expected - {"VIEW DEFINITION"}:
            change("GRANT VIEW DEFINITION TO [qf_reader]", expected)
    with session() as db:
        check(baseline(db) == original, "restored grants")
    signal(directory, "permission.restored")
    wait_signal(directory, "physical.ready")
    with session() as db:
        check(baseline(db) == original, "identity before rebuild")
    change("ALTER INDEX ALL ON [qf_fixture].[sample] REBUILD", expected)
    with session() as db:
        pin, digest, new = baseline(db)
        old = original[2]
        check(
            pin != original[0]
            and digest == original[1]
            and new[0] == old[0]
            and new[1] != old[1]
            and new[2] != old[2],
            "expected new storage with unchanged SQL",
        )
    signal(directory, "physical.changed")
    wait_signal(directory, "physical.denied")


def verify_client(directory: Path, sha: str) -> None:
    wait_signal(directory, "reader-result.json", 10)
    path = directory / "reader-result.json"
    check(not path.is_symlink() and path.is_file(), "invalid client report")
    expected = {
        "worker_sha256": sha,
        "error": None,
        "passed": [
            "reader_inventory",
            "computed_denied",
            "confirmed_rows",
            "row_bound",
            "byte_bound",
            "cancelled",
            "timeout",
            "reopen",
            "permission_stale",
            "permission_restored",
            "physical_stale",
        ],
    }
    for _ in range(20):
        with path.open("rb") as stream:
            data = stream.read(1025)
        if data.endswith(b"}"):
            break
        sleep(0.05)
    check(
        len(data) <= 1024 and json.loads(data) == expected, "incomplete client report"
    )


def main() -> None:
    pyodbc.pooling = False
    binary = ROOT / "dist/check-sqlserver-observed/queryflow-reader-check.exe"
    sha = sha256(binary.read_bytes()).hexdigest()
    directory = (
        Path(os.environ["PUBLIC"])
        / "Documents"
        / ("QueryFlowSqlServerQA-observed-" + sha[:8])
    )
    if not directory.is_dir() or directory.is_symlink() or directory.is_junction():
        raise RuntimeError("expected staged QA directory")
    staged = directory / binary.name
    check(
        list(directory.iterdir()) == [staged]
        and not staged.is_symlink()
        and sha256(staged.read_bytes()).hexdigest() == sha,
        "expected a fresh matching QA package",
    )
    with session() as db:
        original = baseline(db)
        check(
            original[0]
            == (ROOT / "dist/sqlserver-qa-353.pin").read_text(encoding="ascii").strip(),
            "expired DBA pin",
        )
        db.execute(ACTIVE, original[1]).fetchall()
        signal(directory, "dba.ready")
        print(
            "DBA READY (10 min). Switch to QueryFlowQaReader and run the verified package --observed.",
            flush=True,
        )
        cancel = observe(db, directory, original[1], True)
        timeout = observe(db, directory, original[1], False)
    print("Both requests observed and gone", cancel, timeout, flush=True)
    maintenance(directory, original)
    verify_client(directory, sha)
    record = {
        "worker_sha256": sha,
        "cancel": cancel,
        "timeout": timeout,
        "permission_restored": True,
        "storage_changed": True,
    }
    with (ROOT / "dist" / ("server-result-" + sha[:8] + ".json")).open(
        "x", encoding="ascii"
    ) as output:
        json.dump(record, output)
    print("DBA PASS. READ_ONLY restored. Retire the old pin.")


if __name__ == "__main__":
    main()

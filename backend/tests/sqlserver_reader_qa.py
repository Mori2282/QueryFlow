"""Opt-in QA binary only. Use in the dedicated reader's interactive Windows session."""

import ctypes
import json
import sys
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import UUID

from app.catalog import (
    CatalogRefresh,
    CatalogScopeUpdate,
    CatalogSelection,
    CatalogStatus,
    SchemaCatalog,
)
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileInput,
    ProfileSettings,
    TlsVerification,
)
from app.connections.repository import ProfileRepository
from app.connections.service import ConnectionManager
from app.connectors.domain import ProbeCode
from app.connectors.worker import WORKER_FLAG, worker_main
from app.query_execution.contracts import (
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryLimits,
    QueryResult,
)
from app.query_execution.service import QueryExecutor
from app.storage import SettingsStore

READ = "SELECT id, amount FROM sample ORDER BY id"
WIDE = "SELECT id, '" + ("x" * 180) + "' AS label FROM sample ORDER BY id"
LONG = (
    "WITH series AS (SELECT a.id AS id FROM sample AS a "
    "JOIN sample AS b ON a.id >= 1 JOIN sample AS c ON b.id >= 1 "
    "JOIN sample AS d ON c.id >= 1 JOIN sample AS e ON d.id >= 1) "
    "SELECT MAX(a.id+b.id+c.id+d.id+e.id+f.id) AS total FROM series AS a "
    "JOIN series AS b ON a.id >= 1 JOIN series AS c ON b.id >= 1 "
    "JOIN series AS d ON c.id >= 1 JOIN series AS e ON d.id >= 1 "
    "JOIN series AS f ON e.id >= 1"
)


class CheckFailed(Exception):
    pass


def check(ok: object, label: str) -> None:
    if not ok:
        raise CheckFailed(label)


def reader_desktop() -> bool:
    name = ctypes.create_unicode_buffer(256)
    n = ctypes.c_ulong(256)
    user = ctypes.c_wchar_p()
    size = ctypes.c_ulong()
    api = ctypes.windll.wtsapi32
    if (
        not ctypes.windll.advapi32.GetUserNameW(name, ctypes.byref(n))
        or ctypes.windll.shell32.IsUserAnAdmin()
    ):
        return False
    if not api.WTSQuerySessionInformationW(
        None, -1, 5, ctypes.byref(user), ctypes.byref(size)
    ):
        return False
    try:
        return name.value == user.value == "QueryFlowQaReader"
    finally:
        api.WTSFreeMemory(user)


def wait_signal(directory: Path, label: str, seconds: int = 30) -> None:
    end = monotonic() + seconds
    while monotonic() < end:
        if (directory / label).is_file():
            return
        sleep(0.03)
    raise CheckFailed("missing DBA signal " + label)


def signal(directory: Path, label: str) -> None:
    (directory / label).touch(exist_ok=False)


def select_scope(catalog: SchemaCatalog, source: UUID, pin: str) -> None:
    catalog.refresh(
        source, CatalogRefresh(revision=1, schema_name="qf_fixture", consent=True)
    )
    end = monotonic() + 14
    while monotonic() < end:
        state = catalog.read(source)
        if state and state.status != CatalogStatus.RUNNING:
            check(state.status == CatalogStatus.READY, "catalog " + str(state.code))
            break
        sleep(0.05)
    current = catalog.execution_snapshot(source)
    if not current:
        raise CheckFailed("snapshot")
    snapshot, actual = current
    check(actual is not None, "reader policy")
    check(actual == pin, "DBA inventory mismatch")
    catalog.set_scope(
        source,
        CatalogScopeUpdate(
            version=snapshot.version,
            scope_revision=snapshot.scope_revision,
            selection=(CatalogSelection(relation="sample", columns=("id", "amount")),),
        ),
    )


def exercise(
    executor: QueryExecutor,
    source: UUID,
    passed: list[str],
    catalog: SchemaCatalog,
    observer: Path | None,
) -> None:
    def run(
        sql: str,
        limits: QueryLimits = QueryLimits(),
        cancel: bool = False,
        change: str | None = None,
    ) -> QueryResult:
        preview = executor.preview(source, sql, limits)
        validation = preview.validation
        check(
            preview.canonical_sql
            and validation.query_version
            and validation.canonical_version,
            "Guard rejected QA scenario",
        )
        assert validation.query_version and validation.canonical_version
        confirmation = QueryConfirmation(
            source_id=source,
            validation_id=validation.validation_id,
            query_version=validation.query_version,
            canonical_version=validation.canonical_version,
            consent=True,
        )
        if change:
            assert observer
            signal(observer, change + ".ready")
            wait_signal(observer, change + ".changed")
        started = monotonic()
        job = executor.start(confirmation)
        if cancel:
            if observer:
                wait_signal(observer, "cancel.active", 9)
                signal(observer, "cancel.requested")
            else:
                sleep(2)
            pending = executor.cancel(job.id)
            check(pending and pending.result is None, "cancel pending")
        while monotonic() - started < limits.timeout_seconds + 4:
            state = executor.read(job.id)
            if state and state.result:
                return state.result
            sleep(0.04)
        raise RuntimeError("job deadline")

    check(
        executor.preview(source, "SELECT derived FROM sample").canonical_sql is None,
        "computed",
    )
    passed.append("computed_denied")
    result = run(READ)
    check(
        result.code == ProbeCode.OK
        and result.columns == ("id", "amount")
        and result.rows == ((1, 10), (2, 20))
        and not result.truncated,
        "ordered read " + result.code,
    )
    passed.append("confirmed_rows")
    result = run(READ, QueryLimits(rows=1))
    check(
        result.code == ProbeCode.OK and result.rows == ((1, 10),) and result.truncated,
        "rows",
    )
    passed.append("row_bound")
    result = run(WIDE, QueryLimits(result_bytes=256))
    check(
        result.code == ProbeCode.OK
        and result.truncated
        and len(result.rows) < 2
        and len(result.model_dump_json().encode()) <= 256,
        "bytes",
    )
    passed.append("byte_bound")
    for cancel in (True, False):
        result = run(LONG, QueryLimits(timeout_seconds=12 if cancel else 5), cancel)
        expected = ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT
        check(
            result.code == expected and not result.rows,
            expected + " got " + result.code,
        )
        passed.append(expected.value)
        if observer:
            signal(observer, expected.value + ".client")
            wait_signal(observer, expected.value + ".gone")
    check(run(READ).rows == ((1, 10), (2, 20)), "read after cancellation")
    passed.append("reopen")
    if observer:
        for change in ("permission", "physical"):
            result = run(READ, change=change)
            check(
                result.code == QueryCode.STALE_SCOPE
                and not result.rows
                and catalog.execution_snapshot(source) is None,
                "stale " + change,
            )
            passed.append(change + "_stale")
            signal(observer, change + ".denied")
            if change == "permission":
                wait_signal(observer, "permission.restored")
                select_scope(catalog, source, deployment_pin())
                check(run(READ).rows == ((1, 10), (2, 20)), "read after restore")
                passed.append("permission_restored")


def deployment_pin() -> str:
    return (
        Path(__file__)
        .with_name("sqlserver-qa-353.pin")
        .read_text(encoding="ascii")
        .strip()
    )


def main() -> int:
    if not getattr(sys, "frozen", False) or not reader_desktop():
        print("Use the QueryFlowQaReader desktop.")
        return 2
    binary = Path(sys.executable)
    observer = binary.parent if sys.argv[1:] == ["--observed"] else None
    if observer and not (observer / "dba.ready").is_file():
        print("Start the DBA observer first.")
        return 2
    pin = deployment_pin()
    passed: list[str] = []
    error = None
    try:
        with ExitStack() as stack:
            store = SettingsStore(
                Path(stack.enter_context(TemporaryDirectory())) / "profile"
            )
            stack.callback(store.close)
            store.migrate()
            manager = ConnectionManager(ProfileRepository(store))
            stack.callback(manager.close)
            catalog = SchemaCatalog(manager)
            stack.callback(catalog.close)
            executor = QueryExecutor(manager, catalog, sqlserver_pin=pin)
            stack.callback(executor.close)
            profile = manager.create(
                ProfileInput(
                    settings=ProfileSettings(
                        name="Synthetic SQL Server",
                        kind=ConnectionKind.SQL_SERVER,
                        auth=Authentication.INTEGRATED,
                        tls=TlsVerification.FULL,
                        host="127.0.0.1",
                        port=14330,
                        database="QueryFlowTest",
                        timeout_seconds=10,
                    )
                )
            )
            source = profile.id
            select_scope(catalog, source, pin)
            passed.append("reader_inventory")
            exercise(executor, source, passed, catalog, observer)
    except QueryFailure as failure:
        error = failure.code.value
    except CheckFailed as failed:
        error = str(failed)
    except Exception as exc:
        error = type(exc).__name__
    record = {
        "worker_sha256": sha256(binary.read_bytes()).hexdigest(),
        "passed": passed,
        "error": error,
    }
    output = binary.with_name("reader-result.json")
    with output.open("x", encoding="utf-8") as file:
        json.dump(record, file)
    print("FAIL" if error else "PASS", passed, error or "")
    return int(error is not None)


if __name__ == "__main__":
    if sys.argv[1:] == [WORKER_FLAG]:
        raise SystemExit(worker_main(sqlserver_pin=deployment_pin()))
    raise SystemExit(main())

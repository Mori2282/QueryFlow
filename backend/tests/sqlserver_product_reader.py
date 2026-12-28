"""External interactive fixture controller. Never an app entrypoint or worker."""

import json
import os
import sys
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID

from sqlserver_vectors import (
    LARGE,
    LONG,
    READ,
    THOUSAND,
    WIDE,
    CheckFailed,
    check,
    reader_desktop,
    signal,
    wait_signal,
)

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
from app.connectors import worker
from app.connectors.domain import ProbeCode
from app.query_execution.contracts import (
    MAX_RESULT_BYTES,
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryLimits,
    QueryResult,
)
from app.query_execution.service import QueryExecutor
from app.storage import SettingsStore

PROFILE = ProfileSettings(
    name="Synthetic read",
    kind=ConnectionKind.SQL_SERVER,
    auth=Authentication.INTEGRATED,
    tls=TlsVerification.FULL,
    host="127.0.0.1",
    port=14330,
    database="QueryFlowTest",
    timeout_seconds=10,
)


def select(catalog: SchemaCatalog, source: UUID) -> None:
    catalog.refresh(
        source, CatalogRefresh(revision=1, schema_name="qf_fixture", consent=True)
    )
    end = monotonic() + 14
    while monotonic() < end:
        state = catalog.read(source)
        if state and state.status != CatalogStatus.RUNNING:
            check(state.status == CatalogStatus.READY, "metadata " + str(state.code))
            break
        sleep(0.05)
    current = catalog.execution_snapshot(source)
    if not current:
        raise CheckFailed("catalog")
    snapshot, _ = current
    check(catalog.window_for(snapshot), "no matching grant")
    catalog.set_scope(
        source,
        CatalogScopeUpdate(
            version=snapshot.version,
            scope_revision=snapshot.scope_revision,
            selection=(CatalogSelection(relation="sample", columns=("id", "amount")),),
        ),
    )


def exercise(
    executor: QueryExecutor, source: UUID, folder: Path, passed: list[str]
) -> None:
    def prepare(sql: str, limits: QueryLimits) -> QueryConfirmation:
        preview = executor.preview(source, sql, limits)
        info = preview.validation
        if (
            not preview.canonical_sql
            or not info.query_version
            or not info.canonical_version
        ):
            raise CheckFailed("Guard")
        print(preview.canonical_sql, flush=True)
        return QueryConfirmation(
            source_id=source,
            validation_id=info.validation_id,
            query_version=info.query_version,
            canonical_version=info.canonical_version,
            consent=True,
        )

    def finish(job: UUID) -> QueryResult:
        end = monotonic() + 32
        while monotonic() < end:
            state = executor.read(job)
            if state and state.result:
                return state.result
            sleep(0.04)
        raise CheckFailed("job deadline")

    def read(sql: str, limits: QueryLimits = QueryLimits()) -> QueryResult:
        result = finish(executor.start(prepare(sql, limits)).id)
        check(result.code == ProbeCode.OK, "read " + result.code)
        check(len(result.model_dump_json().encode()) <= limits.result_bytes, "overflow")
        return result

    check(
        executor.preview(source, "SELECT derived FROM sample").canonical_sql is None,
        "computed",
    )
    passed.append("computed_denied")
    expected = ((1, 10), (2, 20))
    confirm = prepare(READ, QueryLimits())
    second = prepare(READ, QueryLimits())
    third = prepare(READ, QueryLimits())
    job = executor.start(confirm)
    parallel = executor.start(second)
    try:
        executor.start(third)
    except QueryFailure as exc:
        check(exc.code == QueryCode.BUSY, "wrong concurrency error")
    else:
        raise CheckFailed("third job admitted")
    try:
        executor.start(confirm)
    except QueryFailure as exc:
        check(exc.code == QueryCode.PREVIEW_EXPIRED, "wrong replay error")
    else:
        raise CheckFailed("replay")
    result = finish(job.id)
    check(finish(parallel.id).rows == expected, "parallel read")
    check(
        result.rows == expected and not result.truncated, "ordered read " + result.code
    )
    passed.extend(["confirmed_rows", "two_slots", "replay_denied"])
    first = read(READ, QueryLimits(rows=1))
    check(first.rows == expected[:1] and first.truncated, "row bound")
    many = read(THOUSAND)
    check(len(many.rows) == 1000 and many.truncated, "1000")
    passed.append("row_bound")
    wide = read(WIDE)
    check(len(wide.rows) == 2 and not wide.truncated, "wide")
    size = len(wide.model_dump_json().encode())
    for delta in (-1, 0, 1):
        chosen = read(WIDE, QueryLimits(result_bytes=size + delta))
        check(
            chosen.rows == wide.rows[: 1 if delta < 0 else 2]
            and chosen.truncated == (delta < 0),
            "byte edge",
        )
    huge = read(LARGE)
    check(
        huge.truncated
        and 0 < len(huge.rows) < 1000
        and MAX_RESULT_BYTES - 1024
        < len(huge.model_dump_json().encode())
        <= MAX_RESULT_BYTES,
        "512 KiB",
    )
    passed.append("byte_bound")
    for cancel in (True, False):
        answer = prepare(LONG, QueryLimits(timeout_seconds=15 if cancel else 6))
        job = executor.start(answer)
        if cancel:
            wait_signal(folder, "cancel.active", 12)
            signal(folder, "cancel.requested")
            pending = executor.cancel(job.id)
            check(pending and pending.result is None, "not running")
        result = finish(job.id)
        code = ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT
        check(
            result.code == code
            and not result.rows
            and not result.columns
            and not result.truncated,
            "terminal " + result.code,
        )
        passed.append(code.value)
        signal(folder, code.value + ".client")
        wait_signal(folder, code.value + ".gone", 10)
    check(read(READ).rows == expected, "reopen")
    passed.append("reopen")


def main() -> None:
    check(getattr(sys, "frozen", False) and reader_desktop(), "reader session")
    binary = Path(os.environ["LOCALAPPDATA"]) / "QueryFlow" / "queryflow-backend.exe"
    sha = sha256(binary.read_bytes()).hexdigest()
    check(sys.argv[1:] == [sha], "installed worker SHA-256")
    folder = Path(os.environ["PUBLIC"]) / "Documents" / ("QueryFlow-354E-" + sha[:8])
    check(
        not folder.is_symlink()
        and not folder.is_junction()
        and (folder / "dba.ready").is_file()
        and not (folder / "reader-result.json").exists(),
        "observer",
    )
    passed: list[str] = []

    def command(environment: dict[str, str]) -> list[str]:
        # Only test wiring: direct every child to the installed release EXE.
        check(sha256(binary.read_bytes()).hexdigest() == sha, "worker replaced")
        environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        return [str(binary), worker.WORKER_FLAG]

    print(
        "QueryFlowTest / qf_fixture.sample. Read id and amount, limits, joins, cancel and timeout. No parameters. No database changes."
    )
    check(
        input("Type READ to approve this fixed synthetic suite: ").strip() == "READ",
        "consent",
    )
    with ExitStack() as stack:
        stack.enter_context(patch.object(worker, "_command", command))
        store = SettingsStore(
            Path(stack.enter_context(TemporaryDirectory())) / "profile"
        )
        stack.callback(store.close)
        store.migrate()
        manager = ConnectionManager(ProfileRepository(store))
        stack.callback(manager.close)
        catalog = SchemaCatalog(manager)
        stack.callback(catalog.close)
        executor = QueryExecutor(manager, catalog)
        stack.callback(executor.close)
        source = manager.create(ProfileInput(settings=PROFILE)).id
        select(catalog, source)
        passed.append("reader_inventory")
        exercise(executor, source, folder, passed)
    with (folder / "reader-result.json").open("x", encoding="ascii") as output:
        json.dump({"worker_sha256": sha, "passed": passed}, output)
    signal(folder, "reader.done")
    print("PASS", passed)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__)
        raise SystemExit(1) from None

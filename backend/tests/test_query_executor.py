import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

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
from app.connections.service import ConnectionManager, verify_sqlite
from app.connectors.domain import Deadline, ProbeCode, ProbeInput
from app.connectors.sqlite import SqliteConnector
from app.query_execution.contracts import (
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryLimits,
    QueryPreview,
    QueryResult,
    VerifiedQuery,
)
from app.query_execution.service import QueryExecutor
from app.storage import SettingsStore

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Native SQLite file policy"
)
SETTINGS = ProfileSettings(
    kind=ConnectionKind.SQLITE,
    name="Synthetic",
    timeout_seconds=8,
    auth=Authentication.NONE,
    tls=TlsVerification.NONE,
)


def refresh(catalog: SchemaCatalog, id: UUID) -> None:
    catalog.refresh(id, CatalogRefresh(revision=1, schema_name="main", consent=True))
    until = monotonic() + 10
    while monotonic() < until:
        state = catalog.read(id)
        if state and state.status == CatalogStatus.READY:
            return
        if state and state.status == CatalogStatus.FAILED:
            pytest.fail(str(state.code))
        sleep(0.02)
    pytest.fail("Catalog refresh timed out")


@pytest.fixture
def source(
    tmp_path: Path,
) -> Iterator[tuple[ConnectionManager, SchemaCatalog, UUID, Path]]:
    path = tmp_path / "synthetic #1.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE sample (id INTEGER, label TEXT)").close()
        db.executemany(
            "INSERT INTO sample VALUES (?, ?)", [(i, "данные" * 10) for i in range(600)]
        ).close()
    store = SettingsStore(tmp_path / "profile")
    store.migrate()
    profiles = ConnectionManager(ProfileRepository(store))
    catalog = SchemaCatalog(profiles)
    try:
        choice = profiles.select_file(path)
        id = profiles.create(
            ProfileInput(settings=SETTINGS, file_selection_id=choice.id)
        ).id
        refresh(catalog, id)
        state = catalog.execution_snapshot(id)
        assert state is not None
        snapshot, evidence = state
        assert evidence is not None and evidence not in snapshot.model_dump_json()
        catalog.set_scope(
            id,
            CatalogScopeUpdate(
                version=snapshot.version,
                scope_revision=snapshot.scope_revision,
                selection=(
                    CatalogSelection(relation="sample", columns=("id", "label")),
                ),
            ),
        )
        yield profiles, catalog, id, path
    finally:
        catalog.close()
        profiles.close()
        store.close()


def accept(preview: QueryPreview) -> QueryConfirmation:
    info = preview.validation
    assert preview.canonical_sql and info.query_version and info.canonical_version
    return QueryConfirmation(
        validation_id=info.validation_id,
        source_id=info.source_id,
        query_version=info.query_version,
        canonical_version=info.canonical_version,
        consent=True,
    )


def wait(executor: QueryExecutor, id: UUID) -> QueryResult:
    until = monotonic() + 12
    while monotonic() < until:
        state = executor.read(id)
        assert state is not None
        if state.result is not None:
            return state.result
        sleep(0.02)
    pytest.fail("Query job timed out")


@pytest.mark.parametrize(
    "frame",
    [
        '{"code":"timeout","columns":["id"],"rows":[[1]],"truncated":true}',
        '{"code":"cancelled","columns":["id"]}',
        '{"code":"query_failed","rows":[[1]]}',
        '{"code":"stale_scope","truncated":true}',
        '{"code":"ok","columns":[]}',
        '{"code":"ok","columns":["id"],"rows":[[1],[]]}',
        '{"code":"ok","columns":["id"],"rows":[[1,2]]}',
        '{"code":"ok","columns":[null]}',
        '{"code":"ok","columns":["id"],"rows":[[true]]}',
        '{"code":"ok","columns":["id"],"truncated":"true"}',
    ],
)
def test_inconsistent_worker_frames_are_rejected(frame: str) -> None:
    with pytest.raises(ValidationError):
        QueryResult.model_validate_json(frame)


def test_empty_result_and_empty_truncated_prefix_are_distinct() -> None:
    for truncated in (True, False):
        result = QueryResult(code=ProbeCode.OK, columns=("id",), truncated=truncated)
        assert QueryResult.model_validate_json(result.model_dump_json()) == result
    for code in (ProbeCode.TIMEOUT, ProbeCode.CANCELLED, QueryCode.QUERY_FAILED):
        assert not QueryResult.checked(QueryResult(code=code), QueryLimits()).rows


def test_inconsistent_reply_is_never_cached(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    profiles, catalog, id, _ = source
    base = QueryResult(code=ProbeCode.OK, columns=("id",), rows=((1,),))
    replies = iter(
        [
            base.model_copy(update={"code": ProbeCode.TIMEOUT}),
            base.model_copy(update={"rows": ((1, 2),)}),
            base.model_copy(update={"rows": ((1,), (2,))}),
            base.model_copy(update={"rows": (("x" * 256,),)}),
        ]
    )

    def run(*args: object) -> QueryResult:
        return next(replies)

    executor = QueryExecutor(profiles, catalog, run=run)
    jobs = []
    try:
        for _index in range(4):
            preview = executor.preview(
                id, "SELECT id FROM sample", QueryLimits(rows=1, result_bytes=256)
            )
            job = executor.start(accept(preview))
            jobs.append(job.id)
            assert wait(executor, job.id) == QueryResult(code=ProbeCode.INTERNAL_ERROR)
        catalog.invalidate(id)
        for job_id in jobs:
            assert wait(executor, job_id) == QueryResult(code=ProbeCode.INTERNAL_ERROR)
    finally:
        executor.close()


def test_exact_confirmation_and_native_result_limits(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    profiles, catalog, id, path = source
    queries = QueryExecutor(profiles, catalog)
    original = path.read_bytes()
    try:
        preview = queries.preview(
            id, "SELECT id, label FROM sample ORDER BY id", QueryLimits(rows=3)
        )
        confirmation = accept(preview)
        assert queries.preview(id, "SELECT * FROM sample").canonical_sql is None
        for update in (
            {"consent": False},
            {"source_id": uuid4()},
            {"query_version": "0" * 64},
            {"canonical_version": "0" * 64},
        ):
            with pytest.raises(QueryFailure, match=QueryCode.CONFIRMATION_REQUIRED):
                queries.start(confirmation.model_copy(update=update))
        with pytest.raises(ValidationError):
            QueryConfirmation.model_validate(
                confirmation.model_dump() | {"parameters": [42]}
            )
        job = queries.start(confirmation)
        with pytest.raises(QueryFailure, match=QueryCode.PREVIEW_EXPIRED):
            queries.start(confirmation)
        result = wait(queries, job.id)
        assert result.code == ProbeCode.OK and result.truncated
        assert result.columns == ("id", "label")
        assert result.rows == tuple((i, "данные" * 10) for i in range(3))

        bounded = queries.preview(
            id, "SELECT label FROM sample", QueryLimits(result_bytes=256)
        )
        result = wait(queries, queries.start(accept(bounded)).id)
        assert (
            result.code == ProbeCode.OK and result.truncated and len(result.rows) == 1
        )
        assert len(result.model_dump_json().encode("utf-8")) <= 256
        aggregate = queries.preview(
            id, "WITH q AS (SELECT id FROM sample) SELECT COUNT(*) AS n FROM q"
        )
        result = wait(queries, queries.start(accept(aggregate)).id)
        assert result.code == ProbeCode.OK and result.rows == ((600,),)
        assert path.read_bytes() == original and list(
            path.parent.glob("*.sqlite*")
        ) == [path]

        denied = catalog.execution_snapshot(id)
        assert denied is not None
        snapshot, _ = denied
        catalog.set_scope(
            id,
            CatalogScopeUpdate(
                version=snapshot.version,
                scope_revision=snapshot.scope_revision,
                selection=(),
            ),
        )
        state = queries.read(job.id)
        assert state is not None and state.result is not None
        assert state.result.code == QueryCode.STALE_SCOPE and not state.result.rows
    finally:
        queries.close()


def test_exact_utf8_result_boundary(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    profiles, catalog, id, _ = source
    executor = QueryExecutor(profiles, catalog)
    try:
        for text in ("x" * 200, "данные" * 20):
            expected = QueryResult(
                code=ProbeCode.OK, columns=("label",), rows=((text,),)
            )
            size = len(expected.model_dump_json().encode())
            for budget in (size - 1, size, size + 1):
                preview = executor.preview(
                    id,
                    f"SELECT '{text}' AS label FROM sample LIMIT 1",
                    QueryLimits(result_bytes=budget),
                )
                result = wait(executor, executor.start(accept(preview)).id)
                assert result.code == ProbeCode.OK
                assert result.rows == (() if budget < size else expected.rows)
                assert result.truncated == (budget < size)
                assert len(result.model_dump_json().encode()) <= budget
    finally:
        executor.close()


def test_same_description_recreated_table_invalidates_approval(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    profiles, catalog, id, path = source
    queries = QueryExecutor(profiles, catalog)
    try:
        prior = catalog.execution_snapshot(id)
        assert prior is not None
        identity = verify_sqlite(path)[1]
        preview = accept(queries.preview(id, "SELECT id FROM sample"))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TABLE sample").close()
            db.execute("CREATE TABLE sample (id INTEGER, label TEXT)").close()
            db.execute("INSERT INTO sample VALUES (99, 'new')").close()
        assert verify_sqlite(path)[1] == identity
        result = wait(queries, queries.start(preview).id)
        assert result.code == QueryCode.STALE_SCOPE and not result.rows
        state = catalog.read(id)
        assert state is not None and state.status == CatalogStatus.STALE
        refresh(catalog, id)
        current = catalog.execution_snapshot(id)
        assert current is not None
        assert current[0].metadata == prior[0].metadata
        assert current[0].version != prior[0].version and not current[0].selection
    finally:
        queries.close()


def test_read_handle_prevents_concurrent_schema_changes(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    _, _, _, path = source
    target = ProbeInput(SETTINGS, path, verify_sqlite(path)[1])
    with SqliteConnector().checked_connection(
        target, Deadline(monotonic() + 5, lambda: False)
    ):
        with (
            pytest.raises(sqlite3.OperationalError),
            closing(sqlite3.connect(path, timeout=0)) as writer,
        ):
            writer.execute("CREATE TABLE new_table (id INTEGER)").close()


def test_two_workers_cancel_and_stop_on_scope_revocation(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
) -> None:
    profiles, catalog, id, _ = source
    started = 0
    lock, ready = Lock(), Event()

    def run(
        _: ProbeInput,
        _query: VerifiedQuery,
        interrupted: Callable[[], bool],
        expires: float,
    ) -> QueryResult:
        nonlocal started
        with lock:
            started += 1
            if started == 2:
                ready.set()
        while not interrupted() and monotonic() < expires:
            sleep(0.02)
        return QueryResult(code=ProbeCode.CANCELLED)

    queries = QueryExecutor(profiles, catalog, run=run)
    try:
        confirmations = [
            accept(queries.preview(id, "SELECT id FROM sample")) for _ in range(3)
        ]
        first, second = [queries.start(item) for item in confirmations[:2]]
        assert ready.wait(4)
        with pytest.raises(QueryFailure, match=QueryCode.BUSY):
            queries.start(confirmations[2])
        queries.cancel(first.id)
        assert wait(queries, first.id).code == ProbeCode.CANCELLED
        catalog.invalidate(id)
        assert wait(queries, second.id).code == QueryCode.STALE_SCOPE
        with pytest.raises(QueryFailure, match=QueryCode.STALE_SCOPE):
            queries.start(confirmations[2])
    finally:
        queries.close()
    assert queries.read(first.id) is None


@pytest.mark.parametrize(
    ("kind", "evidence"),
    [
        (ConnectionKind.POSTGRESQL, None),
        (ConnectionKind.SQL_SERVER, None),
        (ConnectionKind.SQL_SERVER, "a" * 64),
    ],
)
def test_server_execution_is_closed_without_a_concurrency_proof(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
    kind: ConnectionKind,
    evidence: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profiles, catalog, id, _ = source
    state = catalog.execution_snapshot(id)
    assert state is not None
    monkeypatch.setattr(
        catalog,
        "execution_snapshot",
        lambda _: (state[0].model_copy(update={"dialect": kind}), evidence),
    )
    executor = QueryExecutor(profiles, catalog)
    try:
        with pytest.raises(QueryFailure, match=QueryCode.UNSUPPORTED_SOURCE):
            executor.preview(id, "SELECT id FROM sample")
    finally:
        executor.close()


@pytest.mark.parametrize("cancel", [False, True])
def test_real_worker_stops_without_partial_rows(
    source: tuple[ConnectionManager, SchemaCatalog, UUID, Path],
    cancel: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profiles, catalog, id, _ = source
    queries = QueryExecutor(profiles, catalog)
    launched = Event()
    children: list[subprocess.Popen[bytes]] = []
    spawn = subprocess.Popen

    def observe(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        child = spawn(*args, **kwargs)
        children.append(child)
        launched.set()
        return child

    monkeypatch.setattr(subprocess, "Popen", observe)
    try:
        preview = queries.preview(
            id,
            "SELECT SUM(a.id + b.id + c.id) FROM sample AS a "
            "JOIN sample AS b ON a.id >= 0 JOIN sample AS c ON b.id >= 0",
            QueryLimits(timeout_seconds=10 if cancel else 1),
        )
        started = monotonic()
        job = queries.start(accept(preview))
        assert launched.wait(4)
        if cancel:
            queries.cancel(job.id)
        result = wait(queries, job.id)
        assert result.code == (ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT)
        assert not result.rows and len(children) == 1 and children[0].poll() is not None
        assert monotonic() - started < 5
    finally:
        queries.close()

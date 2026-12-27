"""Only the isolated, TLS-verified cluster created by scripts/test-postgres.ps1."""

import os
from collections.abc import Iterator
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from uuid import UUID

import psycopg
import pytest
from pydantic import SecretStr

from app.catalog import (
    CatalogRefresh,
    CatalogScopeUpdate,
    CatalogSelection,
    CatalogStatus,
    SchemaCatalog,
)
from app.connections.credentials import CredentialInput, CredentialStorage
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
from app.query_execution.contracts import (
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryLimits,
    QueryPreview,
    QueryResult,
)
from app.query_execution.service import QueryExecutor
from app.storage import SettingsStore

PORT = os.environ.get("QUERYFLOW_TEST_POSTGRES_PORT")
pytestmark = pytest.mark.skipif(not PORT, reason="Temporary PostgreSQL 17 cluster only")
type DB = psycopg.Connection[tuple[Any, ...]]
type Source = tuple[SchemaCatalog, QueryExecutor, UUID]


@pytest.fixture
def admin() -> Iterator[DB]:
    assert PORT and os.environ.get("PGPASSWORD") and os.environ.get("PGSSLROOTCERT")
    fixture = Path(os.environ["PGSSLROOTCERT"]).resolve().parent.parent
    assert fixture.parent == Path(__file__).resolve().parents[2] / "dist"
    assert fixture.name.startswith("test-postgres-")
    with psycopg.connect(
        host="localhost",
        hostaddr="127.0.0.1",
        port=int(PORT),
        dbname="qf_execution",
        user="qf_owner",
        sslmode="verify-full",
        gssencmode="disable",
        autocommit=True,
        options="-c statement_timeout=5000",
    ) as db:
        assert db.execute("SELECT current_setting('queryflow.fixture')").fetchone() == (
            fixture.name,
        )
        yield db


def refresh(catalog: SchemaCatalog, source: UUID) -> None:
    catalog.refresh(
        source, CatalogRefresh(revision=1, schema_name="analytics", consent=True)
    )
    end = monotonic() + 15
    while monotonic() < end:
        state = catalog.read(source)
        assert state is not None
        if state.status == CatalogStatus.READY:
            return
        assert state.status == CatalogStatus.RUNNING, state.code
        sleep(0.05)
    pytest.fail("Catalog deadline")


@pytest.fixture
def source(tmp_path: Path) -> Iterator[Source]:
    assert PORT
    store = SettingsStore(tmp_path / "profile")
    store.migrate()
    manager = ConnectionManager(ProfileRepository(store))
    catalog = SchemaCatalog(manager)
    executor = QueryExecutor(manager, catalog)
    try:
        profile = manager.create(
            ProfileInput(
                settings=ProfileSettings(
                    kind=ConnectionKind.POSTGRESQL,
                    auth=Authentication.PASSWORD,
                    tls=TlsVerification.FULL,
                    name="Synthetic",
                    host="localhost",
                    port=int(PORT),
                    database="qf_execution",
                    username="qf_reader",
                    timeout_seconds=10,
                )
            )
        )
        manager.set_credential(
            profile.id,
            CredentialInput(
                revision=1,
                password=SecretStr("fixture-reader"),
                storage=CredentialStorage.SESSION,
            ),
        )
        refresh(catalog, profile.id)
        state = catalog.execution_snapshot(profile.id)
        assert state is not None
        snapshot, evidence = state
        assert evidence and evidence not in snapshot.model_dump_json()
        catalog.set_scope(
            profile.id,
            CatalogScopeUpdate(
                version=snapshot.version,
                scope_revision=snapshot.scope_revision,
                selection=(
                    CatalogSelection(
                        relation="orders", columns=("id", "amount", "label")
                    ),
                    CatalogSelection(relation="series", columns=("id",)),
                ),
            ),
        )
        yield catalog, executor, profile.id
    finally:
        executor.close()
        catalog.close()
        manager.close()
        store.close()


def accept(preview: QueryPreview) -> QueryConfirmation:
    info = preview.validation
    assert info.query_version and info.canonical_version and preview.canonical_sql, (
        info.reasons
    )
    return QueryConfirmation(
        validation_id=info.validation_id,
        source_id=info.source_id,
        query_version=info.query_version,
        canonical_version=info.canonical_version,
        consent=True,
    )


def wait(executor: QueryExecutor, job: UUID) -> QueryResult:
    end = monotonic() + 18
    while monotonic() < end:
        state = executor.read(job)
        assert state
        if state.result:
            return state.result
        sleep(0.05)
    pytest.fail("Job deadline")


def test_confirmed_query(source: Source) -> None:
    _, executor, id = source
    preview = executor.preview(
        id,
        "SELECT id, label, SUM(amount) OVER (PARTITION BY amount) AS total FROM orders ORDER BY id",
    )
    confirmation = accept(preview)
    with pytest.raises(QueryFailure, match="confirmation_required"):
        executor.start(confirmation.model_copy(update={"canonical_version": "0" * 64}))
    job = executor.start(confirmation)
    with pytest.raises(QueryFailure, match="preview_expired"):
        executor.start(confirmation)
    result = wait(executor, job.id)
    assert result.code == ProbeCode.OK
    assert result.columns == ("id", "label", "total")
    assert result.rows == ((1, "one", 20), (2, "two", 20), (3, "three", 20))
    assert not result.truncated


def test_exact_result_bytes(source: Source) -> None:
    _, executor, id = source
    text = "данные" * 20
    sql = f"SELECT '{text}' AS label FROM orders LIMIT 1"
    expected = QueryResult(code=ProbeCode.OK, columns=("label",), rows=((text,),))
    size = len(expected.model_dump_json().encode())
    for budget in (size - 1, size, size + 1):
        preview = executor.preview(id, sql, QueryLimits(result_bytes=budget))
        result = wait(executor, executor.start(accept(preview)).id)
        assert result.code == ProbeCode.OK
        assert result.rows == (() if budget < size else expected.rows)
        assert result.truncated == (budget < size)
        assert len(result.model_dump_json().encode()) <= budget


def test_result_bounds_and_empty_projection(source: Source) -> None:
    _, executor, id = source
    for sql, limits, count, truncated in (
        ("SELECT id FROM series ORDER BY id", QueryLimits(rows=3), 3, True),
        (
            "SELECT id FROM series ORDER BY id",
            QueryLimits(result_bytes=256),
            None,
            True,
        ),
        ("SELECT id FROM series WHERE id < 0", QueryLimits(), 0, False),
    ):
        result = wait(
            executor, executor.start(accept(executor.preview(id, sql, limits))).id
        )
        assert result.code == ProbeCode.OK and result.columns == ("id",)
        assert result.truncated is truncated
        assert len(result.model_dump_json().encode()) <= limits.result_bytes
        if count is not None:
            assert len(result.rows) == count
        else:
            assert 0 < len(result.rows) < 1000
        assert result.rows == tuple((i + 1,) for i in range(len(result.rows)))


@pytest.mark.parametrize(
    ("change", "restore"),
    [
        (
            "REVOKE SELECT ON analytics.orders FROM qf_reader",
            "GRANT SELECT ON analytics.orders TO qf_reader",
        ),
        (
            "GRANT UPDATE(amount) ON analytics.orders TO qf_reader",
            "REVOKE UPDATE(amount) ON analytics.orders FROM qf_reader",
        ),
        (
            "GRANT USAGE ON SEQUENCE analytics.sequence_probe TO qf_reader",
            "REVOKE USAGE ON SEQUENCE analytics.sequence_probe FROM qf_reader",
        ),
        (
            "ALTER TABLE analytics.orders ADD COLUMN extra int",
            "ALTER TABLE analytics.orders DROP COLUMN extra",
        ),
        (
            "CREATE TABLE analytics.branch () INHERITS (analytics.orders)",
            "DROP TABLE analytics.branch",
        ),
        (
            "ALTER EVENT TRIGGER queryflow_ddl_v1 DISABLE",
            "ALTER EVENT TRIGGER queryflow_ddl_v1 ENABLE ALWAYS",
        ),
    ],
)
def test_changed_policy_discards_preview(
    source: Source, admin: DB, change: str, restore: str
) -> None:
    catalog, executor, id = source
    confirmation = accept(executor.preview(id, "SELECT id FROM orders"))
    admin.execute(change).close()
    try:
        result = wait(executor, executor.start(confirmation).id)
        assert result.code == QueryCode.STALE_SCOPE and not result.rows
        assert catalog.execution_snapshot(id) is None
    finally:
        admin.execute(restore).close()


def test_same_shape_identity_and_scope(source: Source, admin: DB) -> None:
    catalog, executor, id = source
    old = catalog.execution_snapshot(id)
    assert old
    confirmation = accept(executor.preview(id, "SELECT id FROM series"))
    with admin.transaction():
        admin.execute("ALTER TABLE analytics.series RENAME TO previous_series").close()
        admin.execute(
            "REVOKE SELECT ON analytics.previous_series FROM qf_reader"
        ).close()
        admin.execute("CREATE TABLE analytics.series(id integer)").close()
        admin.execute("GRANT SELECT ON analytics.series TO qf_reader").close()
    try:
        result = wait(executor, executor.start(confirmation).id)
        assert result.code == QueryCode.STALE_SCOPE and not result.rows
        refresh(catalog, id)
        new = catalog.execution_snapshot(id)
        assert new and new[0].metadata == old[0].metadata
        assert new[1] and new[1] != old[1] and not new[0].selection
    finally:
        with admin.transaction():
            admin.execute("DROP TABLE analytics.series").close()
            admin.execute(
                "ALTER TABLE analytics.previous_series RENAME TO series"
            ).close()
            admin.execute("GRANT SELECT ON analytics.series TO qf_reader").close()


def test_ddl_first_and_disabled_policy(source: Source, admin: DB) -> None:
    catalog, executor, id = source
    sql = "SELECT id FROM orders"
    approved = accept(executor.preview(id, sql))
    with admin.transaction(force_rollback=True):
        admin.execute("COMMENT ON TABLE analytics.orders IS 'uncommitted'").close()
        result = wait(executor, executor.start(approved).id)
        assert result.code == QueryCode.STALE_SCOPE and not result.rows
        assert catalog.execution_snapshot(id) is None
    admin.execute("ALTER EVENT TRIGGER queryflow_ddl_v1 DISABLE").close()
    try:
        refresh(catalog, id)
        state = catalog.execution_snapshot(id)
        assert state and state[1] is None
        with pytest.raises(QueryFailure, match="unsupported_source"):
            executor.preview(id, sql)
    finally:
        admin.execute("ALTER EVENT TRIGGER queryflow_ddl_v1 ENABLE ALWAYS").close()


LONG_QUERY = (
    "SELECT COUNT(*) AS n FROM series AS a JOIN series AS b ON a.id > b.id "
    "JOIN series AS c ON b.id > c.id"
)


def active_reader(admin: DB, canonical: str) -> int | None:
    with admin.execute(
        """
        SELECT pid FROM pg_stat_activity WHERE usename='qf_reader' AND datname=current_database()
        AND state='active' AND query=%s
        AND EXISTS(SELECT FROM pg_locks WHERE pid=pg_stat_activity.pid
          AND locktype='advisory' AND mode='ShareLock' AND granted)
        """,
        (canonical,),
    ) as cur:
        row = cur.fetchone()
        return int(row[0]) if row else None


@pytest.mark.parametrize("cancel", [True, False])
def test_real_ddl_barrier_and_server_cleanup(
    source: Source, admin: DB, cancel: bool
) -> None:
    _, executor, id = source
    preview = executor.preview(
        id, LONG_QUERY, QueryLimits(timeout_seconds=15 if cancel else 9)
    )
    job = executor.start(accept(preview))
    assert preview.canonical_sql
    end = monotonic() + 8
    while not (pid := active_reader(admin, preview.canonical_sql)):
        state = executor.read(job.id)
        assert state and not state.result and monotonic() < end, state
        sleep(0.05)
    if cancel:
        admin.execute("SET lock_timeout='300ms'").close()
        for ddl in (
            "ALTER TABLE analytics.series ADD COLUMN extra int",
            "ALTER SCHEMA analytics RENAME TO moved",
            "CREATE TABLE analytics.branch () INHERITS (analytics.series)",
            "REVOKE SELECT ON analytics.series FROM qf_reader",
        ):
            with pytest.raises(psycopg.errors.LockNotAvailable), admin.transaction():
                admin.execute(ddl).close()
                pytest.fail("DDL passed the reader barrier")
        assert active_reader(admin, preview.canonical_sql) == pid
        executor.cancel(job.id)
    result = wait(executor, job.id)
    assert result.code == (ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT)
    assert not result.rows
    end = monotonic() + 2
    while (
        admin.execute("SELECT FROM pg_stat_activity WHERE pid=%s", (pid,)).fetchone()
        is not None
    ):
        assert monotonic() < end, "PostgreSQL session outlived cancellation"
        sleep(0.05)

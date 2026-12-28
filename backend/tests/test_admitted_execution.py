"""Ordinary catalog, Guard and one-shot executor with in-memory machine policy."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from uuid import UUID

import pytest
from sqlserver_vectors import LARGE, LONG, READ, THOUSAND, WIDE
from test_query_executor import accept, wait
from test_sqlserver_admission import SID
from test_sqlserver_executor import OBSERVED, RAW, REF, SQL, TARGET
from test_sqlserver_executor import metadata as metadata

from administration.publisher import issue, revoke
from app.catalog import (
    CatalogRefresh,
    CatalogScopeUpdate,
    CatalogSelection,
    CatalogStatus,
    SchemaCatalog,
)
from app.connections.domain import ProfileInput
from app.connections.repository import ProfileRepository
from app.connections.service import ConnectionManager
from app.connectors.domain import IntrospectionResult, ProbeCode, ProbeInput
from app.connectors.metadata import SchemaMetadata
from app.query_execution import windows_admission
from app.query_execution.contracts import (
    QueryCode,
    QueryFailure,
    QueryResult,
    VerifiedQuery,
)
from app.query_execution.service import QueryExecutor
from app.storage import SettingsStore


class Policy:
    raw: bytes | None = RAW
    rotate: bool = False

    def renew(self) -> None:
        self.raw = issue(OBSERVED, RAW, datetime.now(UTC).replace(microsecond=0))


@pytest.fixture
def admitted(
    tmp_path: Path, metadata: SchemaMetadata, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Policy, SchemaCatalog, UUID, QueryExecutor]]:
    policy = Policy()
    monkeypatch.setattr(windows_admission, "read_trusted", lambda: policy.raw)
    monkeypatch.setattr(windows_admission, "process_sid", lambda: SID)
    store = SettingsStore(tmp_path / "profile")
    store.migrate()
    manager = ConnectionManager(ProfileRepository(store))
    source = manager.create(ProfileInput(settings=TARGET.settings)).id
    payload = IntrospectionResult(
        code=ProbeCode.OK,
        elapsed_ms=1,
        metadata=metadata,
        execution_evidence=OBSERVED.inventory_sha256,
        sqlserver_binding=OBSERVED,
    )
    reply = IntrospectionResult.model_validate_json(payload.model_dump_json())
    assert reply == payload

    def inspect(
        target: ProbeInput, schema: str | None, cancelled: Event
    ) -> IntrospectionResult:
        if policy.rotate:
            policy.renew()
        return reply

    catalog = SchemaCatalog(manager, run=inspect)
    executor = QueryExecutor(manager, catalog)
    try:
        yield policy, catalog, source, executor
    finally:
        executor.close()
        catalog.close()


def select(catalog: SchemaCatalog, source: UUID) -> None:
    catalog.refresh(
        source, CatalogRefresh(revision=1, schema_name="sales", consent=True)
    )
    until = monotonic() + 3
    while monotonic() < until:
        state = catalog.read(source)
        if state and state.status == CatalogStatus.READY:
            snapshot = state.snapshot
            assert snapshot and not snapshot.selection
            assert OBSERVED.inventory_sha256 not in state.model_dump_json()
            catalog.set_scope(
                source,
                CatalogScopeUpdate(
                    version=snapshot.version,
                    scope_revision=snapshot.scope_revision,
                    selection=(CatalogSelection(relation="items", columns=("id",)),),
                ),
            )
            return
        sleep(0.01)
    pytest.fail("No metadata")


Context = tuple[Policy, SchemaCatalog, UUID, QueryExecutor]


def test_external_workload_is_inside_guard_subset(admitted: Context) -> None:
    _, catalog, source, executor = admitted
    select(catalog, source)
    state = catalog.execution_snapshot(source)
    assert state
    snapshot = state[0]
    catalog.set_scope(
        source,
        CatalogScopeUpdate(
            version=snapshot.version,
            scope_revision=snapshot.scope_revision,
            selection=(CatalogSelection(relation="items", columns=("id", "amount")),),
        ),
    )
    for sql in (READ, LONG, LARGE, THOUSAND, WIDE):
        preview = executor.preview(source, sql.replace("sample", "items"))
        assert preview.canonical_sql, preview.validation.reasons


@pytest.mark.parametrize("rotate", [True, False])
def test_unbound_catalog_needs_refresh_and_scope(
    admitted: Context, rotate: bool
) -> None:
    policy, catalog, source, executor = admitted
    policy.rotate = rotate
    if not rotate:
        policy.raw = None
    select(catalog, source)
    with pytest.raises(QueryFailure, match=QueryCode.UNSUPPORTED_SOURCE):
        executor.preview(source, SQL)
    policy.rotate = False
    if not rotate:
        policy.renew()
    select(catalog, source)
    assert executor.preview(source, SQL).canonical_sql


def test_new_issue_does_not_inherit_consent(admitted: Context) -> None:
    policy, catalog, source, executor = admitted
    select(catalog, source)
    preview = executor.preview(source, SQL)
    assert REF.digest not in preview.model_dump_json()
    answer = accept(preview)
    policy.renew()
    with pytest.raises(QueryFailure, match=QueryCode.STALE_SCOPE):
        executor.start(answer)
    with pytest.raises(QueryFailure, match=QueryCode.PREVIEW_EXPIRED):
        executor.start(answer)
    assert catalog.execution_snapshot(source) is None


@pytest.mark.parametrize("in_flight", [True, False])
def test_lost_policy_cancels_and_discards(
    admitted: Context, in_flight: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy, catalog, source, executor = admitted
    select(catalog, source)

    def run(
        target: ProbeInput,
        query: VerifiedQuery,
        interrupted: Callable[[], bool],
        expires: float,
    ) -> QueryResult:
        assert query.publication == REF
        if in_flight:
            policy.raw = revoke(RAW, datetime.now(UTC).replace(microsecond=0))
            assert interrupted()
        return QueryResult(code=ProbeCode.OK, columns=("id",), rows=((1,),))

    monkeypatch.setattr(executor, "_run", run)
    job = executor.start(accept(executor.preview(source, SQL)))
    if not in_flight:
        assert wait(executor, job.id).rows == ((1,),)
        policy.raw = None
    assert wait(executor, job.id) == QueryResult(code=QueryCode.STALE_SCOPE)
    assert catalog.execution_snapshot(source) is None

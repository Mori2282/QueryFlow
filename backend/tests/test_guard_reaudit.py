from hashlib import sha256

import pytest
from test_sql_guard import FixtureCatalog

from app.catalog import SchemaCatalog, _Entry
from app.connections.domain import ConnectionKind
from app.connectors.metadata import RelationDependency, SchemaMetadata
from app.sql_guard.contracts import BlockReason
from app.sql_guard.service import SqlGuard


@pytest.mark.parametrize(
    "dependency", [RelationDependency.INDIRECT, RelationDependency.UNKNOWN]
)
def test_dependency_change_alone_revokes_scope(dependency: RelationDependency) -> None:
    fixture = FixtureCatalog(ConnectionKind.POSTGRESQL)
    prior = fixture.state.snapshot
    assert prior is not None
    table, *others = prior.metadata.relations
    changed = table.model_copy(update={"dependency": dependency})
    metadata = prior.metadata.model_copy(update={"relations": (changed, *others)})
    entry = _Entry(fixture.state, (prior.profile_revision, 1, None))
    SchemaCatalog._save(fixture.source, entry, prior.dialect, metadata, prior)
    current = entry.state.snapshot
    assert current is not None and entry.state.structure_changed
    assert (
        current.version != prior.version
        and current.scope_revision != prior.scope_revision
    )
    assert current.selection == ()


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        ("dependency", BlockReason.RELATION_NOT_ALLOWED),
        ("origin", BlockReason.COLUMN_NOT_ALLOWED),
    ],
)
def test_missing_classification_on_wire_fails_closed(
    kind: ConnectionKind, missing: str, reason: BlockReason
) -> None:
    fixture = FixtureCatalog(kind)
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    raw = snapshot.metadata.model_dump(mode="json")
    orders = raw["relations"][0]
    target = orders if missing == "dependency" else orders["columns"][0]
    del target[missing]
    updated = snapshot.model_copy(
        update={"metadata": SchemaMetadata.model_validate(raw)}
    )
    fixture.state = fixture.state.model_copy(update={"snapshot": updated})
    decision = SqlGuard(fixture).validate(fixture.source, "SELECT id FROM orders")
    assert decision.result.reasons == (reason,)
    assert decision.canonical_sql is None and decision.result.canonical_version is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_distinct_literals_change_both_versions(kind: ConnectionKind) -> None:
    fixture = FixtureCatalog(kind)
    guard = SqlGuard(fixture)
    versions = set()
    for sql in (
        "SELECT id FROM orders WHERE amount > 1",
        "SELECT id FROM orders WHERE amount > 2",
    ):
        decision = guard.validate(fixture.source, sql)
        assert decision.canonical_sql is not None
        assert decision.result.query_version == sha256(sql.encode()).hexdigest()
        assert (
            decision.result.canonical_version
            == sha256(decision.canonical_sql.encode()).hexdigest()
        )
        versions.add(decision.result.canonical_version)
    assert len(versions) == 2

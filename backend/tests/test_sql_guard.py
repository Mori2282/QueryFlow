import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.catalog import CatalogSelection, CatalogSnapshot, CatalogState, CatalogStatus
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import Deadline, ProbeInput
from app.connectors.metadata import (
    ColumnMetadata,
    ColumnOrigin,
    RelationDependency,
    RelationKind,
    RelationMetadata,
    SchemaMetadata,
)
from app.connectors.postgres import PostgresConnector
from app.connectors.sqlite import SqliteConnector
from app.sql_guard.contracts import BlockReason, ValidationStatus
from app.sql_guard.service import SqlGuard


class FixtureCatalog:
    def __init__(self, kind: ConnectionKind = ConnectionKind.SQLITE) -> None:
        self.source = uuid4()
        self.schema = "main" if kind is ConnectionKind.SQLITE else "sales"
        datatype = "int" if kind is ConnectionKind.SQL_SERVER else "integer"
        relations = [
            self.relation("orders", ("id", "amount", "private"), datatype),
            self.relation("items", ("id", "order_id"), datatype),
            self.relation("Order Detail", ("Item ID",), datatype),
            self.relation("summary", ("id",), datatype, RelationKind.VIEW),
            self.relation("blocked", ("id",), datatype),
        ]
        self.state = CatalogState(
            operation_id=uuid4(),
            status=CatalogStatus.READY,
            snapshot=CatalogSnapshot(
                source_id=self.source,
                profile_revision=3,
                dialect=kind,
                version=uuid4(),
                scope_revision=uuid4(),
                refreshed_at=datetime.now(UTC),
                metadata=SchemaMetadata(
                    database="fixture",
                    schemas=(self.schema,),
                    schema_name=self.schema,
                    relations=tuple(relations),
                    partial=False,
                ),
                selection=(
                    CatalogSelection(relation="orders", columns=("id", "amount")),
                    CatalogSelection(relation="items", columns=("id", "order_id")),
                    CatalogSelection(relation="Order Detail", columns=("Item ID",)),
                    CatalogSelection(relation="summary", columns=("id",)),
                ),
            ),
        )

    @staticmethod
    def relation(
        name: str,
        fields: tuple[str, ...],
        datatype: str,
        kind: RelationKind = RelationKind.TABLE,
    ) -> RelationMetadata:
        return RelationMetadata(
            name=name,
            kind=kind,
            comment=None,
            dependency=RelationDependency.STANDALONE
            if kind is RelationKind.TABLE
            else RelationDependency.INDIRECT,
            columns=tuple(
                ColumnMetadata(
                    name=field,
                    data_type=datatype,
                    nullable=False,
                    comment=None,
                    origin=ColumnOrigin.STORED,
                )
                for field in fields
            ),
            primary_key=None,
            unique_keys=(),
            foreign_keys=(),
            indexes=(),
        )

    def read(self, source: UUID) -> CatalogState | None:
        return self.state if self.source == source else None


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, amount FROM orders WHERE amount > 0 ORDER BY id",
        "SELECT COUNT(*) AS quantity, COUNT(DISTINCT amount) AS amounts FROM orders",
        "SELECT o.id, SUM(o.amount) AS total FROM orders AS o JOIN items AS i "
        "ON o.id=i.order_id GROUP BY o.id HAVING SUM(o.amount)>10 ORDER BY total",
        "WITH recent AS (SELECT id, amount FROM orders) SELECT id FROM recent WHERE amount > 0",
        "WITH recent AS (SELECT id FROM orders), chosen AS (SELECT id FROM recent) SELECT id FROM chosen",
        "SELECT r.id FROM (SELECT id FROM orders) AS r",
        "SELECT id FROM orders WHERE id IN (SELECT order_id FROM items)",
        "SELECT o.id FROM orders AS o WHERE EXISTS (SELECT i.id FROM items AS i)",
        "SELECT id, (SELECT MAX(amount) FROM orders) AS largest FROM items",
        "SELECT id FROM orders UNION ALL SELECT id FROM items ORDER BY id",
        "SELECT id, ROW_NUMBER() OVER (PARTITION BY id ORDER BY amount) AS rn FROM orders",
        "SELECT amount + 1 AS next_amount FROM orders WHERE amount BETWEEN 1 AND 20",
    ],
)
def test_approved_read_only_shapes(kind: ConnectionKind, query: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, query)
    assert decision.result.status is ValidationStatus.APPROVED, decision.result.reasons
    assert decision.canonical_sql is not None
    assert decision.result.query_version
    assert decision.result.used_objects
    assert all(
        item.schema_name == fixture.schema for item in decision.result.used_objects
    )
    assert all("private" not in item.columns for item in decision.result.used_objects)


@pytest.mark.parametrize(
    ("kind", "query", "qualified"),
    [
        (
            ConnectionKind.SQLITE,
            'SELECT "Item ID" FROM "Order Detail" LIMIT 10',
            '"main"."Order Detail"',
        ),
        (
            ConnectionKind.POSTGRESQL,
            'SELECT "Item ID" FROM sales."Order Detail" LIMIT 10',
            '"sales"."Order Detail"',
        ),
        (
            ConnectionKind.SQL_SERVER,
            "SELECT TOP (10) [Item ID] FROM [sales].[Order Detail]",
            "[sales].[Order Detail]",
        ),
    ],
)
def test_quoted_identifier_normalization_and_limit(
    kind: ConnectionKind, query: str, qualified: str
) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, query)
    assert decision.canonical_sql is not None, decision.result.reasons
    assert qualified in decision.canonical_sql
    assert decision.result.used_objects[0].columns == ("Item ID",)


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("SELECT FROM", BlockReason.INVALID_SQL),
        (
            "SELECT id FROM orders; SELECT id FROM items",
            BlockReason.MULTIPLE_STATEMENTS,
        ),
        ("CREATE TABLE example(id INTEGER)", BlockReason.UNSUPPORTED_SYNTAX),
        ("INSERT INTO orders VALUES (1, 2, 3)", BlockReason.UNSUPPORTED_SYNTAX),
        ("UPDATE orders SET amount=1", BlockReason.UNSUPPORTED_SYNTAX),
        ("DELETE FROM orders", BlockReason.UNSUPPORTED_SYNTAX),
        ("DROP TABLE orders", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT id INTO sample FROM orders", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT id FROM orders FOR UPDATE", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT id FROM orders OFFSET 3", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT id FROM orders LIMIT 1001", BlockReason.ROW_LIMIT),
        ("SELECT id FROM orders LIMIT -1", BlockReason.ROW_LIMIT),
        ("SELECT * FROM orders", BlockReason.WILDCARD_NOT_ALLOWED),
        ("SELECT o.* FROM orders AS o", BlockReason.WILDCARD_NOT_ALLOWED),
        (
            "SELECT id FROM orders WHERE private = 'fixture-value'",
            BlockReason.COLUMN_NOT_ALLOWED,
        ),
        ("SELECT id FROM orders ORDER BY private", BlockReason.COLUMN_NOT_ALLOWED),
        ("SELECT id FROM blocked", BlockReason.RELATION_NOT_ALLOWED),
        ("SELECT id FROM summary", BlockReason.RELATION_NOT_ALLOWED),
        ("SELECT id FROM outside.orders", BlockReason.RELATION_NOT_ALLOWED),
        ("SELECT id FROM other.sales.orders", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT id FROM pg_catalog.pg_class", BlockReason.RELATION_NOT_ALLOWED),
        (
            "SELECT id FROM orders AS o JOIN items AS i ON i.id=o.id",
            BlockReason.AMBIGUOUS_IDENTIFIER,
        ),
        (
            "SELECT o.id FROM orders AS o JOIN items AS o ON o.id=o.id",
            BlockReason.AMBIGUOUS_IDENTIFIER,
        ),
        ("SELECT imaginary.id FROM orders AS o", BlockReason.COLUMN_NOT_ALLOWED),
        (
            "WITH recent AS (SELECT private FROM orders) SELECT private FROM recent",
            BlockReason.COLUMN_NOT_ALLOWED,
        ),
        (
            "SELECT id FROM orders WHERE id IN (SELECT private FROM orders)",
            BlockReason.COLUMN_NOT_ALLOWED,
        ),
        (
            "SELECT id FROM orders UNION SELECT id FROM blocked",
            BlockReason.RELATION_NOT_ALLOWED,
        ),
        (
            "SELECT id FROM orders UNION SELECT id, order_id FROM items",
            BlockReason.UNSUPPORTED_SYNTAX,
        ),
        ("SELECT unknown_metric(amount) FROM orders", BlockReason.FUNCTION_NOT_ALLOWED),
        ("SELECT id FROM orders WHERE id=:value", BlockReason.UNSUPPORTED_SYNTAX),
        ("SELECT " + "(" * 60 + "1" + ")" * 60, BlockReason.QUERY_COMPLEXITY),
        ("SELECT '" + "a" * 17_000 + "'", BlockReason.QUERY_COMPLEXITY),
    ],
)
def test_ordinary_denials_have_no_candidate_or_input_in_result(
    query: str, reason: BlockReason
) -> None:
    fixture = FixtureCatalog(ConnectionKind.POSTGRESQL)
    decision = SqlGuard(fixture).validate(fixture.source, query)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.result.reasons == (reason,)
    assert decision.result.used_objects == ()
    assert decision.result.query_version is None
    assert decision.canonical_sql is None
    assert "fixture-value" not in decision.result.model_dump_json()


def test_sqlite_attach_is_rejected_without_opening_a_file() -> None:
    fixture = FixtureCatalog()
    result = SqlGuard(fixture).validate(
        fixture.source, "ATTACH DATABASE 'fixture.db' AS example"
    )
    assert result.result.reasons == (BlockReason.UNSUPPORTED_SYNTAX,)
    assert result.canonical_sql is None


def test_parser_fallback_does_not_log_query_literals(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fixture = FixtureCatalog(ConnectionKind.POSTGRESQL)
    with caplog.at_level("WARNING", logger="sqlglot"):
        decision = SqlGuard(fixture).validate(
            fixture.source, "EXPLAIN SELECT 'synthetic-private-value'"
        )
    assert decision.result.status is ValidationStatus.BLOCKED
    assert "synthetic-private-value" not in caplog.text
    assert "synthetic-private-value" not in decision.result.model_dump_json()


@pytest.mark.parametrize(
    ("kind", "query"),
    [
        (ConnectionKind.SQLITE, "PRAGMA user_version"),
        (ConnectionKind.SQLITE, "SELECT id FROM sqlite_schema"),
        (ConnectionKind.SQL_SERVER, "EXECUTE fixture_report"),
        (ConnectionKind.SQL_SERVER, "SELECT id INTO sample FROM orders"),
        (ConnectionKind.SQL_SERVER, "SELECT TOP (1001) id FROM orders"),
        (
            ConnectionKind.POSTGRESQL,
            "WITH RECURSIVE names AS (SELECT id FROM orders) SELECT id FROM names",
        ),
        (
            ConnectionKind.POSTGRESQL,
            "SELECT id FROM orders AS o WHERE EXISTS (SELECT id FROM items WHERE order_id=o.id)",
        ),
    ],
)
def test_dialect_boundaries_deny_unimplemented_forms(
    kind: ConnectionKind, query: str
) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, query)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None


@pytest.mark.parametrize(
    "status", [CatalogStatus.STALE, CatalogStatus.RUNNING, CatalogStatus.FAILED]
)
def test_catalog_must_be_current(status: CatalogStatus) -> None:
    fixture = FixtureCatalog()
    fixture.state = fixture.state.model_copy(update={"status": status})
    result = SqlGuard(fixture).validate(fixture.source, "SELECT id FROM orders").result
    assert result.reasons == (BlockReason.CATALOG_UNAVAILABLE,)


def test_binding_retains_versions_and_exact_input_version() -> None:
    fixture = FixtureCatalog()
    guard = SqlGuard(fixture)
    sql = "SELECT id FROM orders"
    first = guard.validate(fixture.source, sql)
    second = guard.validate(fixture.source, sql)
    changed = guard.validate(fixture.source, sql + ";")
    assert first.canonical_sql and first.canonical_sql == changed.canonical_sql
    assert first.result.validation_id != second.result.validation_id
    assert first.result.query_version == second.result.query_version
    assert first.result.query_version != changed.result.query_version
    assert first.result.canonical_version == changed.result.canonical_version
    assert (
        first.result.canonical_version
        == sha256(first.canonical_sql.encode("utf-8")).hexdigest()
    )
    assert fixture.state.snapshot is not None
    assert first.result.catalog_version == fixture.state.snapshot.version
    assert first.result.policy_version == fixture.state.snapshot.scope_revision
    assert first.result.profile_revision == 3
    assert first.canonical_sql not in repr(first)


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT",
        "SELECT DISTINCT",
        "SELECT 1 AS sample,",
        "SELECT id, FROM orders",
        "SELECT id,, amount FROM orders",
        "SELECT ,id FROM orders",
        "SELECT ABS(1,) AS sample",
        "SELECT id FROM orders WHERE id IN (1,)",
        "SELECT id FROM orders WHERE id IN ()",
        "SELECT id FROM orders GROUP BY",
        "SELECT id FROM orders ORDER BY id,",
        "WITH amounts AS (SELECT) SELECT id FROM amounts",
        "SELECT q.id FROM (SELECT id, FROM orders) AS q",
        "SELECT id FROM orders UNION ALL SELECT",
    ],
)
def test_guard_rejects_missing_sql_elements(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.result.reasons == (BlockReason.INVALID_SQL,)
    assert decision.result.query_version is None
    assert decision.result.canonical_version is None
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_guard_keeps_valid_sql_lists_and_literal_punctuation(
    kind: ConnectionKind,
) -> None:
    fixture = FixtureCatalog(kind)
    sql = (
        "WITH q AS (SELECT id, COALESCE(amount, 0) AS total FROM orders) "
        "SELECT id, total, 'sales, June' AS label FROM q WHERE id IN (1, 2) "
        "ORDER BY total, id; -- report"
    )
    guard = SqlGuard(fixture)
    first = guard.validate(fixture.source, sql)
    assert first.result.status is ValidationStatus.APPROVED
    assert first.canonical_sql is not None
    assert (
        "'sales, June'" in first.canonical_sql
        and "-- report" not in first.canonical_sql
    )
    second = guard.validate(fixture.source, first.canonical_sql)
    assert second.canonical_sql == first.canonical_sql
    assert second.result.query_version == first.result.canonical_version
    assert second.result.canonical_version == first.result.canonical_version
    assert second.result.used_objects == first.result.used_objects


def test_revalidation_fails_when_scope_changes_during_analysis() -> None:
    fixture = FixtureCatalog()

    class ChangedCatalog:
        reads = 0

        def read(self, source: UUID) -> CatalogState | None:
            self.reads += 1
            state = fixture.read(source)
            assert state is not None and state.snapshot is not None
            if self.reads == 1:
                return state
            return state.model_copy(
                update={
                    "snapshot": state.snapshot.model_copy(
                        update={"scope_revision": uuid4()},
                    )
                }
            )

    result = SqlGuard(ChangedCatalog()).validate(
        fixture.source, "SELECT id FROM orders"
    )
    assert result.result.reasons == (BlockReason.CATALOG_CHANGED,)
    assert result.canonical_sql is None


def test_canonical_query_is_accepted_by_read_only_sqlite(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.sqlite"
    with closing(sqlite3.connect(path)) as writable, writable:
        writable.executescript(
            "CREATE TABLE orders (id INTEGER, amount INTEGER, private TEXT);"
            "INSERT INTO orders VALUES (1, 10, 'fixture'), (2, 15, 'fixture');"
        )
    before = path.read_bytes()
    fixture = FixtureCatalog()
    decision = SqlGuard(fixture).validate(
        fixture.source, "SELECT SUM(amount) AS total FROM orders"
    )
    assert decision.canonical_sql is not None
    assert (
        decision.result.canonical_version
        == sha256(decision.canonical_sql.encode("utf-8")).hexdigest()
    )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as readonly:
        readonly.execute("PRAGMA query_only=ON")
        observed = readonly.execute(decision.canonical_sql).fetchone()
    assert observed == (25,)
    assert path.read_bytes() == before


@pytest.mark.parametrize("partial", [False, True])
def test_catalog_requires_complete_schema_and_a_nonempty_scope(partial: bool) -> None:
    fixture = FixtureCatalog()
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    metadata = snapshot.metadata.model_copy(update={"partial": partial})
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": snapshot.model_copy(
                update={
                    "metadata": metadata,
                    "selection": snapshot.selection if partial else (),
                },
            )
        }
    )
    decision = SqlGuard(fixture).validate(fixture.source, "SELECT id FROM orders")
    assert decision.result.reasons == (BlockReason.CATALOG_UNAVAILABLE,)


@pytest.mark.skipif(
    not os.environ.get("QUERYFLOW_TEST_POSTGRES_PORT"),
    reason="Isolated TLS PostgreSQL fixture",
)
def test_canonical_query_on_postgres_tls_fixture() -> None:
    settings = ProfileSettings(
        kind=ConnectionKind.POSTGRESQL,
        name="Fixture",
        timeout_seconds=8,
        auth=Authentication.PASSWORD,
        tls=TlsVerification.FULL,
        host="localhost",
        port=int(os.environ["QUERYFLOW_TEST_POSTGRES_PORT"]),
        database="qf_fixture",
        username="qf_reader",
    )
    target = ProbeInput(settings, password=SecretStr("fixture-reader"))
    connector = PostgresConnector()
    metadata = connector.introspect(
        target, "inventory", Deadline(monotonic() + 8, lambda: False)
    )
    fixture = FixtureCatalog(ConnectionKind.POSTGRESQL)
    assert fixture.state.snapshot is not None
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": fixture.state.snapshot.model_copy(
                update={
                    "metadata": metadata,
                    "selection": (
                        CatalogSelection(relation="parent", columns=("id",)),
                    ),
                },
            )
        }
    )
    decision = SqlGuard(fixture).validate(
        fixture.source, "SELECT COUNT(id) AS count FROM parent"
    )
    assert decision.canonical_sql is not None
    with connector._connection(
        target, Deadline(monotonic() + 8, lambda: False)
    ) as connection:
        with closing(connection.execute("SHOW transaction_read_only")) as state:
            assert state.fetchone() == ("on",)
        with closing(connection.execute(decision.canonical_sql)) as rows:
            assert rows.fetchone() == (0,)

    shapes = connector.introspect(
        target, "audit_shapes", Deadline(monotonic() + 8, lambda: False)
    )
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": snapshot.model_copy(
                update={
                    "metadata": shapes,
                    "selection": (
                        CatalogSelection(relation="plain", columns=("id", "derived")),
                        CatalogSelection(relation="grouped", columns=("id",)),
                        CatalogSelection(relation="root", columns=("id",)),
                    ),
                }
            )
        }
    )
    guard = SqlGuard(fixture)
    leaf_sql = "SELECT id FROM segment"
    assert guard.validate(fixture.source, leaf_sql).result.reasons == (
        BlockReason.RELATION_NOT_ALLOWED,
    )
    selected = fixture.state.snapshot
    assert selected is not None
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": selected.model_copy(
                update={
                    "scope_revision": uuid4(),
                    "selection": (
                        *selected.selection,
                        CatalogSelection(relation="segment", columns=("id",)),
                    ),
                }
            )
        }
    )
    leaf = guard.validate(fixture.source, leaf_sql)
    assert leaf.canonical_sql is not None
    (used,) = leaf.result.used_objects
    assert (used.schema_name, used.relation, used.columns) == (
        "audit_shapes",
        "segment",
        ("id",),
    )
    with (
        connector._connection(
            target, Deadline(monotonic() + 8, lambda: False)
        ) as connection,
        closing(connection.execute(leaf.canonical_sql)) as rows,
    ):
        assert rows.fetchall() == [(19,)]
    for relation in ("grouped", "root"):
        assert guard.validate(
            fixture.source, f"SELECT id FROM {relation}"
        ).result.reasons == (BlockReason.RELATION_NOT_ALLOWED,)
    assert guard.validate(
        fixture.source, "SELECT derived FROM plain"
    ).result.reasons == (BlockReason.COLUMN_NOT_ALLOWED,)
    window_sql = (
        "SELECT SUM(p.id) OVER (PARTITION BY p.id) AS total "
        "FROM audit_shapes.plain AS p"
    )
    window = guard.validate(fixture.source, window_sql)
    assert window.canonical_sql is not None
    with connector._connection(
        target, Deadline(monotonic() + 8, lambda: False)
    ) as connection:
        for text in (window_sql, window.canonical_sql):
            with closing(connection.execute(text)) as rows:
                assert rows.fetchall() == [(7,)]

    readable = guard.validate(fixture.source, "SELECT id FROM plain")
    assert readable.canonical_sql is not None
    with (
        connector._connection(
            target, Deadline(monotonic() + 8, lambda: False)
        ) as connection,
        closing(connection.execute(readable.canonical_sql)) as rows,
    ):
        assert rows.fetchall() == [(7,)]


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "query",
    [
        "SELECT o.* FROM orders AS o",
        "SELECT COUNT(*) FROM blocked",
        "SELECT id FROM orders UNION ALL SELECT private FROM orders",
        "SELECT id FROM orders WHERE ABS(private) > 0",
        "SELECT SUM(amount) OVER (PARTITION BY private) FROM orders",
        "SELECT o.id FROM orders o LEFT JOIN items i ON o.private = i.id",
        "SELECT id FROM orders GROUP BY id HAVING MAX(private) > 1",
        "SELECT id FROM orders ORDER BY ABS(private)",
        "SELECT q.id FROM (SELECT id, private FROM orders) AS q",
        "WITH q AS (SELECT id FROM q) SELECT id FROM q",
        "WITH a AS (SELECT id FROM b), b AS (SELECT id FROM orders) SELECT id FROM a",
        "SELECT id FROM orders AS o JOIN items AS i ON o.id = i.order_id",
        "SELECT id FROM orders WHERE id IN (SELECT id FROM blocked)",
        "SELECT unknown_metric(amount) FROM orders",
        "SELECT id FROM orders; SELECT amount FROM orders",
    ],
)
def test_audit_denial_matrix(kind: ConnectionKind, query: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, query)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.result.reasons
    assert not decision.result.used_objects
    assert decision.result.query_version is None
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_audit_exact_dependencies(kind: ConnectionKind) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(
        fixture.source,
        "WITH q AS (SELECT id, amount FROM orders) "
        "SELECT q.id, SUM(q.amount) AS total FROM q "
        "JOIN items i ON q.id = i.order_id GROUP BY q.id ORDER BY total",
    )
    assert decision.result.status is ValidationStatus.APPROVED
    assert [
        (obj.schema_name, obj.relation, obj.columns)
        for obj in decision.result.used_objects
    ] == [
        (fixture.schema, "items", ("order_id",)),
        (fixture.schema, "orders", ("amount", "id")),
    ]


@pytest.mark.parametrize("revision", ["profile_revision", "version"])
def test_audit_changed_snapshot(revision: str) -> None:
    fixture = FixtureCatalog()
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    changed = snapshot.model_copy(
        update={revision: 4 if revision == "profile_revision" else uuid4()}
    )
    states = iter(
        [fixture.state, fixture.state.model_copy(update={"snapshot": changed})]
    )

    class Reader:
        def read(self, source: UUID) -> CatalogState:
            assert source == fixture.source
            return next(states)

    decision = SqlGuard(Reader()).validate(fixture.source, "SELECT id FROM orders")
    assert decision.result.reasons == (BlockReason.CATALOG_CHANGED,)
    assert decision.canonical_sql is None


@pytest.mark.parametrize("storage", ["VIRTUAL", "STORED"])
def test_sqlite_computed_column_is_visible_but_blocked(storage: str) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(f"CREATE TABLE sample (id INTEGER, n INTEGER AS (1) {storage})")
        db.execute("INSERT INTO sample (id) VALUES (7)")
        sample, partial = SqliteConnector._describe(db, "sample", "table", False)
        assert not partial
        assert [column.origin for column in sample.columns] == [
            ColumnOrigin.STORED,
            ColumnOrigin.COMPUTED,
        ]
        fixture = FixtureCatalog()
        snapshot = fixture.state.snapshot
        assert snapshot is not None
        fixture.state = fixture.state.model_copy(
            update={
                "snapshot": snapshot.model_copy(
                    update={
                        "metadata": snapshot.metadata.model_copy(
                            update={"relations": (sample,)}
                        ),
                        "selection": (
                            CatalogSelection(relation="sample", columns=("id", "n")),
                        ),
                    },
                )
            }
        )
        db.execute("PRAGMA query_only=ON")
        guard = SqlGuard(fixture)
        denied = guard.validate(fixture.source, "SELECT n FROM sample")
        assert denied.result.reasons == (BlockReason.COLUMN_NOT_ALLOWED,)
        assert denied.canonical_sql is None
        readable = guard.validate(fixture.source, "SELECT id FROM sample")
        assert readable.canonical_sql is not None
        with closing(db.execute(readable.canonical_sql)) as rows:
            assert rows.fetchall() == [(7,)]


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    ("dependency", "origin", "reason"),
    [
        (
            RelationDependency.UNKNOWN,
            ColumnOrigin.STORED,
            BlockReason.RELATION_NOT_ALLOWED,
        ),
        (
            RelationDependency.INDIRECT,
            ColumnOrigin.STORED,
            BlockReason.RELATION_NOT_ALLOWED,
        ),
        (
            RelationDependency.STANDALONE,
            ColumnOrigin.UNKNOWN,
            BlockReason.COLUMN_NOT_ALLOWED,
        ),
        (
            RelationDependency.STANDALONE,
            ColumnOrigin.COMPUTED,
            BlockReason.COLUMN_NOT_ALLOWED,
        ),
    ],
)
def test_guard_denies_unverified_dependencies(
    kind: ConnectionKind,
    dependency: RelationDependency,
    origin: ColumnOrigin,
    reason: BlockReason,
) -> None:
    fixture = FixtureCatalog(kind)
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    orders = snapshot.metadata.relations[0]
    changed = orders.model_copy(
        update={
            "dependency": dependency,
            "columns": (
                orders.columns[0].model_copy(update={"origin": origin}),
                *orders.columns[1:],
            ),
        }
    )
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": snapshot.model_copy(
                update={
                    "metadata": snapshot.metadata.model_copy(
                        update={"relations": (changed,)}
                    )
                },
            )
        }
    )
    decision = SqlGuard(fixture).validate(fixture.source, "SELECT id FROM orders")
    assert decision.result.reasons == (reason,)
    assert decision.canonical_sql is None

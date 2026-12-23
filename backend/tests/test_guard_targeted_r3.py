import os
import sqlite3
from contextlib import closing
from hashlib import sha256
from time import monotonic

import pytest
from pydantic import SecretStr
from test_sql_guard import FixtureCatalog

from app.catalog import CatalogSelection
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import Deadline, ProbeInput
from app.connectors.postgres import PostgresConnector
from app.sql_guard.contracts import BlockReason, UsedRelation, ValidationStatus
from app.sql_guard.service import SqlGuard


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(1) OVER (PARTITION BY)",
        "SELECT id FROM orders AS",
        "WITH q AS (SELECT id FROM orders AS /* name */) SELECT id FROM q",
        "SELECT SUM(amount) OVER (PARTITION BY id, ORDER BY amount) FROM orders",
        "SELECT id FROM orders UNION ALL SELECT id FROM items AS ;",
        "SELECT id FROM orders ORDER BY id, /* key */ ;",
    ],
)
def test_incomplete_input_has_no_confirmation(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None
    assert decision.result.query_version is decision.result.canonical_version is None
    assert not decision.result.used_objects


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) OVER () AS total FROM orders",
        "SELECT COUNT(DISTINCT id) AS n FROM orders",
        "SELECT id, SUM(amount) AS total FROM orders GROUP BY id ORDER BY id",
        "WITH q AS (SELECT id, amount FROM orders AS o) "
        "SELECT SUM(amount) OVER (PARTITION BY id ORDER BY amount) AS total FROM q",
    ],
)
def test_complete_forms_keep_identity(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    guard = SqlGuard(fixture)
    decision = guard.validate(fixture.source, sql)
    canonical = decision.canonical_sql
    assert canonical is not None
    assert decision.result.query_version == sha256(sql.encode()).hexdigest()
    assert decision.result.canonical_version == sha256(canonical.encode()).hexdigest()
    repeated = guard.validate(fixture.source, canonical)
    assert repeated.canonical_sql == canonical
    assert repeated.result.used_objects == decision.result.used_objects
    assert len(decision.result.used_objects) == 1


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) OVER FROM orders",
        "SELECT id FROM orders ORDER",
        "SELECT id FROM orders GROUP",
        "SELECT COUNT(DISTINCT) FROM orders",
    ],
)
def test_require_unambiguous_complete_form(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None
    assert decision.result.canonical_version is None


def test_sqlite_ambiguous_aggregate_is_refused() -> None:
    fixture = FixtureCatalog(ConnectionKind.SQLITE)
    sql = "SELECT SUM(amount) OVER FROM orders"
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(
            "CREATE TABLE orders(id INTEGER, amount INTEGER);"
            "INSERT INTO orders VALUES (1,10),(2,20); PRAGMA query_only=ON;"
        ).close()
        with closing(db.execute(sql)) as original:
            assert original.description[0][0] == "OVER"
            rows = original.fetchall()
            assert rows == [(30,)]
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "clause", ["GROUP", "ORDER", "PARTITION", "OVER", "WINDOW", "OFFSET"]
)
@pytest.mark.parametrize(
    "template",
    [
        "SELECT id FROM orders {}",
        "SELECT id {} FROM orders",
        "SELECT id AS {} FROM orders",
    ],
)
def test_clause_prefix_cannot_be_an_alias(
    kind: ConnectionKind, clause: str, template: str
) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, template.format(clause))
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is decision.result.canonical_version is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT ALL id FROM orders",
        "SELECT id FROM orders UNION DISTINCT SELECT id FROM items",
        "SELECT COUNT(ALL id) FROM orders",
        "SELECT id FROM orders WHERE id == 1",
        "SELECT /*+ hint */ id FROM orders",
    ],
)
def test_unlisted_token_rewrites_are_rejected(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.result.reasons == (BlockReason.UNSUPPORTED_SYNTAX,)
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "expression",
    [
        "SUM(DISTINCT)",
        "AVG(DISTINCT amount, id)",
        "ABS(DISTINCT id)",
        "COUNT(DISTINCT *)",
        "COUNT(DISTINCT id) OVER ()",
        "SUM(amount) OVER (group_name)",
        "ROW_NUMBER() OVER ()",
    ],
)
def test_require_supported_aggregate_and_window_arguments(
    kind: ConnectionKind, expression: str
) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(
        fixture.source, f"SELECT {expression} FROM orders"
    )
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_only_bound_names_are_rewritten(kind: ConnectionKind) -> None:
    fixture = FixtureCatalog(kind)
    left, right = ("[", "]") if kind is ConnectionKind.SQL_SERVER else ('"', '"')
    quote = left + "OVER" + right
    sql = f" select sum(o.amount) /* keep spacing */ as {quote} from orders o; -- end"
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.canonical_sql == (
        f"select sum({left}o{right}.{left}amount{right}) /* keep spacing */ as {quote} "
        f"from {left}{fixture.schema}{right}.{left}orders{right} {left}o{right}"
    )


R3_RESULTS = [
    (
        "SELECT SUM(o.amount) OVER () AS total FROM orders o ORDER BY o.id",
        ("total",),
        [(40,), (40,), (40,)],
        ("amount", "id"),
    ),
    (
        "SELECT o.id, SUM(o.amount) OVER (PARTITION BY o.amount ORDER BY o.id) AS total "
        "FROM orders AS o ORDER BY o.id",
        ("id", "total"),
        [(1, 10), (2, 20), (3, 20)],
        ("amount", "id"),
    ),
    (
        "WITH q AS (SELECT id, amount FROM orders) "
        "SELECT amount, COUNT(DISTINCT id) AS n FROM q GROUP BY amount ORDER BY amount",
        ("amount", "n"),
        [(10, 2), (20, 1)],
        ("amount", "id"),
    ),
    (
        "SELECT o.id, 'О''Brien -- note' AS label FROM orders AS o "
        "WHERE o.amount != 20 ORDER BY o.id LIMIT 1; -- end",
        ("id", "label"),
        [(1, "О'Brien -- note")],
        ("amount", "id"),
    ),
]


def _verified_sql(fixture: FixtureCatalog, sql: str, columns: tuple[str, ...]) -> str:
    guard = SqlGuard(fixture)
    decision = guard.validate(fixture.source, sql)
    assert decision.canonical_sql is not None, decision.result.reasons
    assert decision.result.used_objects == (
        UsedRelation(schema_name=fixture.schema, relation="orders", columns=columns),
    )
    repeated = guard.validate(fixture.source, decision.canonical_sql)
    assert repeated.result.used_objects == decision.result.used_objects
    assert repeated.canonical_sql == decision.canonical_sql
    return decision.canonical_sql


@pytest.mark.parametrize(("sql", "labels", "expected", "columns"), R3_RESULTS)
def test_sqlite_original_and_canonical_return_expected_rows(
    sql: str,
    labels: tuple[str, ...],
    expected: list[tuple[object, ...]],
    columns: tuple[str, ...],
) -> None:
    canonical = _verified_sql(FixtureCatalog(), sql, columns)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(
            "CREATE TABLE orders (id INTEGER, amount INTEGER);"
            "INSERT INTO orders VALUES (1,10),(2,10),(3,20); PRAGMA query_only=ON;"
        ).close()
        for form in (sql, canonical):
            with closing(db.execute(form)) as cursor:
                assert tuple(col[0] for col in cursor.description) == labels
                assert cursor.fetchall() == expected


@pytest.mark.skipif(
    not os.environ.get("QUERYFLOW_TEST_POSTGRES_PORT"),
    reason="Isolated TLS PostgreSQL fixture",
)
@pytest.mark.parametrize(("sql", "labels", "expected", "columns"), R3_RESULTS)
def test_postgres_original_and_canonical_return_expected_rows(
    sql: str,
    labels: tuple[str, ...],
    expected: list[tuple[object, ...]],
    columns: tuple[str, ...],
) -> None:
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
    fixture = FixtureCatalog(ConnectionKind.POSTGRESQL)
    fixture.schema = "r3_shapes"
    target = ProbeInput(settings, password=SecretStr("fixture-reader"))
    connector = PostgresConnector()
    metadata = connector.introspect(
        target, fixture.schema, Deadline(monotonic() + 8, lambda: False)
    )
    snapshot = fixture.state.snapshot
    assert snapshot is not None
    fixture.state = fixture.state.model_copy(
        update={
            "snapshot": snapshot.model_copy(
                update={
                    "metadata": metadata,
                    "selection": (
                        CatalogSelection(relation="orders", columns=("id", "amount")),
                    ),
                }
            )
        }
    )
    canonical = _verified_sql(fixture, sql, columns)
    with (
        connector._connection(
            target, Deadline(monotonic() + 8, lambda: False)
        ) as connection,
        connection.transaction(),
    ):
        connection.execute("SET LOCAL search_path = pg_catalog, r3_shapes").close()
        with closing(connection.execute("SHOW transaction_read_only")) as state:
            assert state.fetchone() == ("on",)
        for form in (sql, canonical):
            with closing(connection.execute(form)) as cursor:
                assert cursor.description is not None
                assert tuple(col.name for col in cursor.description) == labels
                assert cursor.fetchall() == expected

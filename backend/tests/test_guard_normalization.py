import sqlite3
from contextlib import closing
from hashlib import sha256

import pytest
from test_sql_guard import FixtureCatalog

from app.connections.domain import ConnectionKind
from app.sql_guard.contracts import ValidationStatus
from app.sql_guard.service import SqlGuard


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    ("template", "required"),
    [
        ("SELECT {} FROM orders", "id"),
        ("SELECT id FROM {}", "orders"),
        ("SELECT amount AS {} FROM orders", "total"),
        ("SELECT id FROM orders AS {}", "o"),
        ("SELECT o.id FROM orders AS {} WHERE o.id > 0", "o"),
        ("SELECT q.id FROM (SELECT id FROM orders) AS {}", "q"),
        ("SELECT SUM(amount) OVER (PARTITION BY {}) FROM orders", "id"),
        (
            "SELECT SUM(amount) OVER (PARTITION BY {} ORDER BY amount) FROM orders",
            "id",
        ),
        ("SELECT SUM(amount) OVER (ORDER BY {}) FROM orders", "id"),
        ("SELECT COUNT(id) FROM orders GROUP BY {}", "id"),
        ("SELECT COUNT(id) FROM orders HAVING {}", "COUNT(id) > 0"),
        ("SELECT id FROM orders WHERE {}", "id > 0"),
        ("SELECT id FROM orders WHERE id BETWEEN 1 AND {}", "2"),
        ("SELECT id FROM orders WHERE id IN (1, {})", "2"),
        ("SELECT o.id FROM orders o JOIN items i ON {}", "i.order_id = o.id"),
        ("SELECT id FROM orders ORDER BY {}", "id"),
        ("SELECT ABS({}) FROM orders", "amount"),
        ("SELECT COALESCE(amount, {}) FROM orders", "0"),
        ("WITH q AS ({}) SELECT id FROM q", "SELECT id FROM orders"),
        ("WITH q {} (SELECT id FROM orders) SELECT id FROM q", "AS"),
        ("SELECT id FROM orders UNION ALL {}", "SELECT id FROM items"),
    ],
)
def test_required_sql_fragment_cannot_disappear(
    kind: ConnectionKind, template: str, required: str
) -> None:
    fixture = FixtureCatalog(kind)
    guard = SqlGuard(fixture)
    complete = guard.validate(fixture.source, template.format(required))
    assert complete.result.status is ValidationStatus.APPROVED, complete.result.reasons
    for replacement in ("", " /* comment */ "):
        incomplete = guard.validate(fixture.source, template.format(replacement))
        assert incomplete.result.status is ValidationStatus.BLOCKED
        assert incomplete.canonical_sql is None
        assert incomplete.result.canonical_version is None
        assert incomplete.result.query_version is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id AS FROM",
        "SELECT id FROM orders AS WHERE",
        "SELECT id FROM orders WINDOW",
        "SELECT id FROM orders OFFSET",
        "SELECT o.id FROM orders o JOIN items i",
    ],
)
def test_missing_clause_body_is_rejected(kind: ConnectionKind, sql: str) -> None:
    fixture = FixtureCatalog(kind)
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.result.status is ValidationStatus.BLOCKED
    assert decision.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_normalization_accepts_complete_native_limit_and_alias(
    kind: ConnectionKind,
) -> None:
    fixture = FixtureCatalog(kind)
    guard = SqlGuard(fixture)
    rejected: tuple[str, ...]
    if kind is ConnectionKind.SQL_SERVER:
        sql = "SELECT TOP (3) id AS [limit] FROM orders"
        rejected = (
            "SELECT TOP () id FROM orders",
            "SELECT id FROM orders LIMIT 3",
            "SELECT id FROM orders ORDER BY id NULLS FIRST",
            "SELECT id FROM orders ORDER BY id DESC NULLS LAST",
        )
    else:
        sql = 'SELECT id AS "limit" FROM orders LIMIT 3'
        rejected = (
            "SELECT id FROM orders LIMIT",
            "SELECT id LIMIT",
            "SELECT id LIMIT AS x",
        )
    decision = guard.validate(fixture.source, sql)
    assert decision.canonical_sql is not None
    for variant in rejected:
        invalid = guard.validate(fixture.source, variant)
        assert invalid.result.status is ValidationStatus.BLOCKED, variant
        assert invalid.canonical_sql is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_empty_window_and_implicit_alias_have_stable_canonical_form(
    kind: ConnectionKind,
) -> None:
    fixture = FixtureCatalog(kind)
    guard = SqlGuard(fixture)
    sql = "select sum(o.amount) over () as total from orders o; -- formatting"
    first = guard.validate(fixture.source, sql)
    assert first.canonical_sql is not None
    assert "over () as " in first.canonical_sql
    assert first.result.query_version == sha256(sql.encode("utf-8")).hexdigest()
    second = guard.validate(fixture.source, first.canonical_sql)
    assert second.canonical_sql == first.canonical_sql
    assert second.result.used_objects == first.result.used_objects
    assert first.result.canonical_version == second.result.query_version
    assert first.result.canonical_version == second.result.canonical_version


@pytest.mark.parametrize(
    ("window", "expected"),
    [("", [(30,), (30,)]), ("PARTITION BY o.id", [(10,), (20,)])],
)
def test_sqlite_source_and_canonical_return_same_rows(
    window: str, expected: list[tuple[int]]
) -> None:
    fixture = FixtureCatalog(ConnectionKind.SQLITE)
    sql = (
        f"SELECT SUM(o.amount) OVER ({window}) AS total FROM orders AS o ORDER BY o.id"
    )
    decision = SqlGuard(fixture).validate(fixture.source, sql)
    assert decision.canonical_sql is not None
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE orders (id INTEGER, amount INTEGER)").close()
        db.executemany("INSERT INTO orders VALUES (?, ?)", [(1, 10), (2, 20)]).close()
        db.execute("PRAGMA query_only=ON").close()
        with closing(db.execute(sql)) as original:
            assert original.fetchall() == expected
        with closing(db.execute(decision.canonical_sql)) as canonical:
            assert canonical.fetchall() == expected

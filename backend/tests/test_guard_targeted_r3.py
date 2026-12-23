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


class UnexpectedApproval(AssertionError):
    pass


@pytest.mark.xfail(
    strict=True, raises=UnexpectedApproval, reason="R3: ambiguous or incomplete input"
)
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
    if decision.result.status is ValidationStatus.APPROVED:
        raise UnexpectedApproval(decision.canonical_sql)
    assert decision.canonical_sql is None
    assert decision.result.canonical_version is None


@pytest.mark.xfail(
    strict=True, raises=UnexpectedApproval, reason="R3: aggregate becomes window"
)
def test_sqlite_aggregate_cardinality_is_preserved_or_refused() -> None:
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
        if decision.canonical_sql is not None:
            with closing(db.execute(decision.canonical_sql)) as canonical:
                actual = canonical.fetchall()
                if actual != rows:
                    raise UnexpectedApproval((rows, actual))

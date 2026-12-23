import sqlite3
from contextlib import closing

import pytest
from sqlglot.tokenizer_core import Token
from test_sql_guard import FixtureCatalog

from app.connections.domain import ConnectionKind
from app.sql_guard import service
from app.sql_guard.canonical import IdentifierEdit, canonicalize
from app.sql_guard.contracts import BlockReason, ValidationStatus


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_changed_literal_with_identical_dependencies_is_rejected(
    kind: ConnectionKind, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = FixtureCatalog(kind)
    guard = service.SqlGuard(fixture)
    sql = "SELECT id FROM orders WHERE amount > 10 ORDER BY id"
    original = guard.validate(fixture.source, sql)
    changed = guard.validate(fixture.source, sql.replace("10", "20"))
    assert original.canonical_sql and changed.canonical_sql
    assert original.result.used_objects == changed.result.used_objects

    def alter_literal(
        text: str,
        tokens: list[Token],
        edits: list[IdentifierEdit],
        dialect: ConnectionKind,
    ) -> str:
        return canonicalize(text, tokens, edits, dialect).replace("10", "20")

    monkeypatch.setattr(service, "canonicalize", alter_literal)
    rejected = guard.validate(fixture.source, sql)
    assert rejected.result.reasons == (BlockReason.UNSUPPORTED_SYNTAX,)
    assert rejected.canonical_sql is rejected.result.canonical_version is None


@pytest.mark.parametrize("kind", list(ConnectionKind))
def test_left_join_keeps_nulls_duplicates_and_aliases(kind: ConnectionKind) -> None:
    fixture = FixtureCatalog(kind)
    sql = (
        "SELECT o.id AS key_id, COUNT(i.id) AS matches_n, SUM(i.id) AS total "
        "FROM orders AS o LEFT JOIN items AS i ON i.order_id = o.id "
        "GROUP BY o.id ORDER BY matches_n DESC, o.id"
    )
    guard = service.SqlGuard(fixture)
    result = guard.validate(fixture.source, sql)
    assert result.result.status is ValidationStatus.APPROVED
    assert result.canonical_sql
    assert [(obj.relation, obj.columns) for obj in result.result.used_objects] == [
        ("items", ("id", "order_id")),
        ("orders", ("id",)),
    ]
    assert (
        guard.validate(fixture.source, result.canonical_sql).canonical_sql
        == result.canonical_sql
    )
    if kind is ConnectionKind.SQLITE:
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(
                "CREATE TABLE orders(id INTEGER, amount INTEGER);"
                "CREATE TABLE items(id INTEGER, order_id INTEGER);"
                "INSERT INTO orders VALUES (1,10),(2,20),(3,30);"
                "INSERT INTO items VALUES (7,2),(8,2),(9,3); PRAGMA query_only=ON;"
            ).close()
            for form in (sql, result.canonical_sql):
                with closing(db.execute(form)) as cursor:
                    assert [col[0] for col in cursor.description] == [
                        "key_id",
                        "matches_n",
                        "total",
                    ]
                    assert cursor.fetchall() == [(2, 2, 15), (3, 1, 9), (1, 0, None)]

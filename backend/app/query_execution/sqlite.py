import sqlite3
from contextlib import closing
from hashlib import sha256
from math import isfinite
from time import monotonic
from typing import BinaryIO

from pydantic import TypeAdapter
from sqlglot import exp

from app.connections.domain import ConnectionKind
from app.connectors.domain import Deadline, ProbeCode, ProbeInput
from app.connectors.sqlite import SqliteConnector, sqlite_evidence
from app.query_execution.contracts import (
    Cell,
    QueryCode,
    QueryFailure,
    QueryResult,
    VerifiedQuery,
)
from app.sql_guard.grammar import parse_sql

FUNCTIONS = frozenset(
    {
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "abs",
        "coalesce",
        "nullif",
        "row_number",
        "rank",
        "dense_rank",
    }
)
ROW_JSON: TypeAdapter[tuple[Cell, ...]] = TypeAdapter(tuple[Cell, ...])


def execute_sqlite(
    target: ProbeInput, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    if sha256(query.sql.encode("utf-8")).hexdigest() != query.canonical_version:
        raise QueryFailure(QueryCode.CONFIRMATION_REQUIRED)

    def check_file(stream: BinaryIO) -> None:
        if sqlite_evidence(stream, deadline) != query.evidence:
            raise QueryFailure(QueryCode.STALE_SCOPE)

    if any(item.schema_name != "main" for item in query.objects):
        raise QueryFailure(QueryCode.STALE_SCOPE)
    allowed = {item.relation: frozenset(item.columns) for item in query.objects}
    tree, _ = parse_sql(query.sql, ConnectionKind.SQLITE)
    # SQLite reports CTE names in the same context field as view names.
    # Only names declared in this statement are permitted, and every physical
    # read still has to match the verified relation and column.
    contexts = {None, *(cte.alias for cte in tree.find_all(exp.CTE))}

    def authorizer(
        action: int,
        name: str | None,
        column: str | None,
        schema: str | None,
        origin: str | None,
    ) -> int:
        if origin in contexts and (
            action == sqlite3.SQLITE_SELECT
            or action == sqlite3.SQLITE_READ
            and schema == "main"
            and name in allowed
            and (column == "" or column in allowed[name])
            or action == sqlite3.SQLITE_FUNCTION
            and column in FUNCTIONS
        ):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    opening = Deadline(
        min(deadline.expires, monotonic() + query.limits.connection_timeout_seconds),
        deadline.cancelled,
    )
    with SqliteConnector().checked_connection(
        target, deadline, capture=check_file, opening=opening
    ) as db:
        db.set_authorizer(None)
        # These settings are fixed and installed before any confirmed text is passed to SQLite.
        with closing(db.execute("PRAGMA hard_heap_limit=67108864")) as cursor:
            if not 0 < cursor.fetchone()[0] <= 67108864:
                raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
        db.execute("PRAGMA temp_store=MEMORY").close()
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
        db.set_authorizer(authorizer)
        deadline.remaining()
        try:
            with closing(db.execute(query.sql, query.parameters)) as cursor:
                return _materialize(cursor, query, deadline)
        except sqlite3.Error as error:
            deadline.remaining()
            if error.sqlite_errorcode in {
                sqlite3.SQLITE_NOTADB,
                sqlite3.SQLITE_CORRUPT,
            }:
                raise
            code = (
                QueryCode.STALE_SCOPE
                if error.sqlite_errorcode == sqlite3.SQLITE_AUTH
                else QueryCode.QUERY_FAILED
            )
            raise QueryFailure(code) from None


def _materialize(
    cursor: sqlite3.Cursor, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    columns = tuple(item[0] for item in cursor.description)
    rows: list[tuple[Cell, ...]] = []
    used = len(
        QueryResult(code=ProbeCode.OK, columns=columns)
        .model_dump_json()
        .encode("utf-8")
    )
    if used > query.limits.result_bytes:
        raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
    truncated = False
    for row in cursor:
        deadline.remaining()
        if len(rows) == query.limits.rows:
            truncated = True
            break
        if any(
            isinstance(v, bytes) or isinstance(v, float) and not isfinite(v)
            for v in row
        ):
            raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
        used += len(ROW_JSON.dump_json(row)) + 1
        if used > query.limits.result_bytes:
            truncated = True
            break
        rows.append(row)
    return QueryResult(
        code=ProbeCode.OK, columns=columns, rows=tuple(rows), truncated=truncated
    )

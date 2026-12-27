"""Execute a confirmed T-SQL batch only against a pinned read-only database."""

from collections.abc import Sequence
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from threading import Event, Thread
from time import monotonic
from typing import cast

from pydantic import TypeAdapter

from app.connections.domain import Authentication, ConnectionKind, TlsVerification
from app.connectors.domain import Deadline, ProbeCode, ProbeFailure, ProbeInput
from app.connectors.metadata import ColumnOrigin
from app.connectors.sqlserver import OdbcCursor, OdbcDriver, SqlServerConnector
from app.query_execution.contracts import (
    Cell,
    QueryCode,
    QueryFailure,
    QueryResult,
    VerifiedQuery,
)

_ROW = TypeAdapter(tuple[Cell, ...])


def _cell(value: object) -> Cell:
    if value is None or isinstance(value, str) or type(value) is int:
        return value
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)


def _stream(
    cursor: OdbcCursor, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    deadline.remaining()
    cursor.execute(query.sql)
    description = cursor.description
    if not description or any(not isinstance(field[0], str) for field in description):
        raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
    columns = tuple(str(field[0]) for field in description)
    used = len(
        QueryResult(code=ProbeCode.OK, columns=columns).model_dump_json().encode()
    )
    if used > query.limits.result_bytes:
        raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
    rows: list[tuple[Cell, ...]] = []
    while True:
        deadline.remaining()
        raw = cursor.fetchone()
        if raw is None:
            if cursor.nextset():
                raise QueryFailure(QueryCode.QUERY_FAILED)
            return QueryResult(code=ProbeCode.OK, columns=columns, rows=tuple(rows))
        if len(rows) == query.limits.rows:
            break
        row = tuple(_cell(value) for value in cast(Sequence[object], raw))
        used += len(_ROW.dump_json(row)) + 1
        if used > query.limits.result_bytes:
            break
        rows.append(row)
    cursor.cancel()
    return QueryResult(
        code=ProbeCode.OK, columns=columns, rows=tuple(rows), truncated=True
    )


def _read(
    cursor: OdbcCursor, driver: OdbcDriver, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    finished = Event()

    def cancel() -> None:
        while not finished.wait(0.025):
            if deadline.cancelled() or monotonic() >= deadline.expires:
                try:
                    cursor.cancel()
                except driver.Error:
                    pass
                return

    watcher = Thread(target=cancel, daemon=True)
    watcher.start()
    try:
        result = _stream(cursor, query, deadline)
        deadline.remaining()
        return result
    except driver.Error as error:
        deadline.remaining()
        if error.args and error.args[0] in ("HYT00", "HYT01"):
            raise ProbeFailure(ProbeCode.TIMEOUT) from None
        if "(229)" in str(error):
            raise QueryFailure(QueryCode.STALE_SCOPE) from None
        raise QueryFailure(QueryCode.QUERY_FAILED) from None
    finally:
        finished.set()
        watcher.join()


def execute_sqlserver(
    target: ProbeInput, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    if sha256(query.sql.encode()).hexdigest() != query.canonical_version:
        raise QueryFailure(QueryCode.CONFIRMATION_REQUIRED)
    settings = target.settings
    if (
        settings.kind is not ConnectionKind.SQL_SERVER
        or settings.auth is not Authentication.INTEGRATED
        or settings.tls is not TlsVerification.FULL
        or not settings.port
        or len(query.objects) != 1
    ):
        raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
    dependency = query.objects[0]
    opening = Deadline(
        min(deadline.expires, monotonic() + query.limits.connection_timeout_seconds),
        deadline.cancelled,
    )
    connector = SqlServerConnector()
    try:
        # Non-pooled ODBC session, no reconnect. Disconnect also rolls back
        # on any error or cancellation before the explicit rollback below.
        with connector._connection(target, opening) as (db, driver):
            opening.remaining()
            db.timeout = max(1, int(deadline.remaining()))
            with closing(db.cursor()) as cursor:
                cursor.execute(
                    "SET ANSI_DEFAULTS ON; SET IMPLICIT_TRANSACTIONS OFF; "
                    "SET ARITHABORT ON; SET NOCOUNT ON; SET LOCK_TIMEOUT 1000; "
                    "BEGIN TRANSACTION"
                )
            metadata, pin = connector.snapshot(
                db, driver, target, dependency.schema_name, deadline
            )
            if pin != query.evidence:
                raise QueryFailure(QueryCode.STALE_SCOPE)
            table = metadata.relations[0]
            if table.name != dependency.relation or not set(dependency.columns) <= {
                c.name for c in table.columns if c.origin is ColumnOrigin.STORED
            }:
                raise QueryFailure(QueryCode.STALE_SCOPE)
            db.timeout = max(1, int(deadline.remaining()))
            with closing(db.cursor()) as cursor:
                result = _read(cursor, driver, query, deadline)
            with closing(db.cursor()) as cursor:
                cursor.execute("ROLLBACK TRANSACTION")
            deadline.remaining()
            return result
    except ProbeFailure as failure:
        if failure.code in (ProbeCode.CANCELLED, ProbeCode.TIMEOUT):
            raise
        raise QueryFailure(QueryCode.STALE_SCOPE) from None

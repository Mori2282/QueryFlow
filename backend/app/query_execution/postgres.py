"""One checked PostgreSQL transaction in a disposable worker."""

from hashlib import sha256
from threading import Event, Thread
from time import monotonic
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter

from app.connections.domain import ConnectionKind, TlsVerification
from app.connectors.domain import Deadline, ProbeCode, ProbeFailure, ProbeInput
from app.connectors.postgres import PostgresConnector
from app.connectors.postgres_policy import acquire_barrier, evidence
from app.query_execution.contracts import (
    Cell,
    QueryCode,
    QueryFailure,
    QueryResult,
    VerifiedQuery,
)

if TYPE_CHECKING:
    from psycopg import Connection
    from psycopg.pq.abc import PGresult

_ROW = TypeAdapter(tuple[Cell, ...])


def _row(result: "PGresult") -> tuple[Cell, ...]:
    values: list[Cell] = []
    for i in range(result.nfields):
        raw = result.get_value(0, i)
        if raw is None:
            values.append(None)
        elif result.ftype(i) in (20, 21, 23):
            values.append(int(raw))
        elif result.ftype(i) in (25, 1043, 1700):
            # Preserve exact decimal output (including AVG), never coerce to float.
            values.append(raw.decode("utf-8"))
        else:
            raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
    return tuple(values)


def _stream(
    db: "Connection[tuple[Any, ...]]", query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    from psycopg import generators, pq

    deadline.remaining()
    pg = db.pgconn
    # Extended protocol accepts just one statement. No wrapping, interpolation,
    # appended LIMIT or new parse/generation of the approved bytes.
    pg.send_query_params(query.sql.encode("utf-8"), None)
    pg.set_single_row_mode()
    db.wait(generators.send(pg))
    rows: list[tuple[Cell, ...]] = []
    columns = None
    used = 0
    while True:
        result = db.wait(generators.fetch(pg))
        deadline.remaining()
        if result is None:
            raise QueryFailure(QueryCode.QUERY_FAILED)
        if result.status not in (pq.ExecStatus.SINGLE_TUPLE, pq.ExecStatus.TUPLES_OK):
            state = result.error_field(pq.DiagnosticField.SQLSTATE)
            if state in (b"57014", b"25P04", b"55P03"):
                raise ProbeFailure(ProbeCode.TIMEOUT)
            if state in (b"42501", b"42P01", b"42703"):
                raise QueryFailure(QueryCode.STALE_SCOPE)
            raise QueryFailure(QueryCode.QUERY_FAILED)
        if columns is None:
            columns = tuple(
                (result.fname(i) or b"").decode("utf-8") for i in range(result.nfields)
            )
            used = len(
                QueryResult(code=ProbeCode.OK, columns=columns)
                .model_dump_json()
                .encode()
            )
            if used > query.limits.result_bytes:
                raise QueryFailure(QueryCode.RESULT_UNSUPPORTED)
        if result.status == pq.ExecStatus.TUPLES_OK:
            if db.wait(generators.fetch(pg)) is not None:
                raise QueryFailure(QueryCode.QUERY_FAILED)
            return QueryResult(code=ProbeCode.OK, columns=columns, rows=tuple(rows))
        if len(rows) == query.limits.rows:
            break
        row = _row(result)
        used += len(_ROW.dump_json(row)) + 1
        if used > query.limits.result_bytes:
            break
        rows.append(row)
    db.cancel_safe(timeout=0.5)
    return QueryResult(
        code=ProbeCode.OK, columns=columns, rows=tuple(rows), truncated=True
    )


def _checked(
    db: "Connection[tuple[Any, ...]]",
    target: ProbeInput,
    query: VerifiedQuery,
    deadline: Deadline,
) -> QueryResult:
    from psycopg import sql

    settings = target.settings
    if db.info.user != settings.username or db.info.dbname != settings.database:
        raise QueryFailure(QueryCode.STALE_SCOPE)
    ms = max(1, int(1000 * deadline.remaining()))
    db.execute(sql.SQL("SET transaction_timeout = {}").format(sql.Literal(ms))).close()
    db.execute("BEGIN ISOLATION LEVEL READ COMMITTED READ ONLY").close()
    db.execute("SET LOCAL row_security = off").close()
    db.execute("SET LOCAL work_mem = '1MB'").close()
    db.execute("SET LOCAL max_parallel_workers_per_gather = 0").close()
    if not acquire_barrier(db):
        raise QueryFailure(QueryCode.STALE_SCOPE)
    schema = query.objects[0].schema_name
    # Also hold native locks against rewrites (e.g. TRUNCATE), in stable order.
    for obj in query.objects:
        if obj.schema_name != schema:
            raise QueryFailure(QueryCode.STALE_SCOPE)
        db.execute(
            sql.SQL("LOCK TABLE ONLY {} IN ACCESS SHARE MODE").format(
                sql.Identifier(schema, obj.relation)
            )
        ).close()
    metadata = PostgresConnector.metadata(db, target, schema, deadline)
    if evidence(db, metadata) != query.evidence:
        raise QueryFailure(QueryCode.STALE_SCOPE)
    ms = max(1, int(1000 * deadline.remaining()))
    db.execute(
        sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(ms))
    ).close()
    return _stream(db, query, deadline)


def execute_postgres(
    target: ProbeInput, query: VerifiedQuery, deadline: Deadline
) -> QueryResult:
    from psycopg import Error, pq

    if sha256(query.sql.encode("utf-8")).hexdigest() != query.canonical_version:
        raise QueryFailure(QueryCode.CONFIRMATION_REQUIRED)
    if (
        target.settings.kind is not ConnectionKind.POSTGRESQL
        or target.settings.tls is not TlsVerification.FULL
        or not query.objects
        or pq.version() < 170000
    ):
        raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)

    opening = Deadline(
        min(deadline.expires, monotonic() + query.limits.connection_timeout_seconds),
        deadline.cancelled,
    )
    # This connection is never pooled. Closing it terminates the read-only
    # transaction on every exit, including early cutoff and protocol errors.
    try:
        with PostgresConnector()._connection(target, opening) as db:
            if db.info.server_version // 10000 != 17:
                raise QueryFailure(QueryCode.STALE_SCOPE)
            finished = Event()

            def monitor() -> None:
                while not finished.wait(0.04):
                    if deadline.cancelled() or monotonic() >= deadline.expires:
                        try:
                            db.cancel_safe(timeout=0.5)
                        except Error:
                            pass
                        return

            watcher = Thread(target=monitor, daemon=True)
            watcher.start()
            try:
                return _checked(db, target, query, deadline)
            except Error as error:
                deadline.remaining()
                if error.sqlstate in ("57014", "25P04", "55P03"):
                    raise ProbeFailure(ProbeCode.TIMEOUT) from None
                raise QueryFailure(QueryCode.STALE_SCOPE) from None
            finally:
                finished.set()
                watcher.join()
    except ProbeFailure as failure:
        if failure.code in (
            ProbeCode.PERMISSION_DENIED,
            ProbeCode.AUTH_FAILED,
            ProbeCode.DATABASE_NOT_FOUND,
            ProbeCode.TLS_ERROR,
        ):
            raise QueryFailure(QueryCode.STALE_SCOPE) from None
        raise

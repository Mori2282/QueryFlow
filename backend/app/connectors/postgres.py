import select
import socket
from collections.abc import Iterator
from contextlib import closing, contextmanager
from threading import Event, Thread
from typing import TYPE_CHECKING, Any

from app.connections.domain import Authentication, ConnectionKind, TlsVerification
from app.connectors.domain import (
    ConnectorManifest,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)
from app.connectors.metadata import SchemaMetadata
from app.connectors.postgres_policy import acquire_barrier, evidence
from app.connectors.server_metadata import POSTGRES_METADATA, Rows, read_metadata

if TYPE_CHECKING:
    from psycopg import Connection

PG_CODES = {
    "28P01": ProbeCode.AUTH_FAILED,
    "28000": ProbeCode.AUTH_FAILED,
    "3D000": ProbeCode.DATABASE_NOT_FOUND,
    "42501": ProbeCode.PERMISSION_DENIED,
    "57014": ProbeCode.TIMEOUT,
}


def postgres_error(state: str | None, diagnostic: str) -> ProbeCode:
    if state is not None and state in PG_CODES:
        return PG_CODES[state]
    # libpq can fail before supplying a structured SQLSTATE.
    message = diagnostic.casefold()
    if "password authentication failed" in message or "pg_hba.conf entry" in message:
        return ProbeCode.AUTH_FAILED
    if "permission denied" in message:
        return ProbeCode.PERMISSION_DENIED
    if "does not exist" in message and "database" in message:
        return ProbeCode.DATABASE_NOT_FOUND
    if any(
        signal in message
        for signal in ("certificate", "ssl error", "ssl is required", "tls")
    ):
        return ProbeCode.TLS_ERROR
    if "timeout" in message or "timed out" in message:
        return ProbeCode.TIMEOUT
    return ProbeCode.SERVER_UNAVAILABLE


def _resolve(host: str, port: int, deadline: Deadline) -> list[str]:
    # getaddrinfo has no portable cancellation API. The resolver can only
    # publish addresses, never open a connection after the worker times out.
    done = Event()
    addresses: list[str] = []

    def resolve() -> None:
        try:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses.extend(dict.fromkeys(str(item[4][0]) for item in records))
        except OSError:
            pass
        finally:
            done.set()

    deadline.remaining()
    Thread(target=resolve, daemon=True, name="queryflow-pg-dns").start()
    while not done.wait(min(0.04, deadline.remaining())):
        pass
    deadline.remaining()
    if not addresses:
        raise ProbeFailure(ProbeCode.DNS_FAILED)
    return addresses[:8]


def _connect(conninfo: str, deadline: Deadline) -> "Connection[tuple[Any, ...]]":
    from psycopg import Connection, OperationalError, pq

    # PQconnectPoll can replace its socket when moving to the next address.
    # The same monotonic deadline covers all attempts and TLS negotiation.
    deadline.remaining()
    pg = pq.PGconn.connect_start(conninfo.encode("utf-8"))
    try:
        status = pq.PollingStatus.WRITING
        while status != pq.PollingStatus.OK:
            delay = min(0.04, deadline.remaining())
            if pg.status == pq.ConnStatus.BAD or status not in (
                pq.PollingStatus.READING,
                pq.PollingStatus.WRITING,
            ):
                raise OperationalError(pg.get_error_message())
            fd = pg.socket
            reading = status == pq.PollingStatus.READING
            try:
                ready = select.select(
                    [fd] if reading else [], [] if reading else [fd], [fd], delay
                )
            except OSError:
                raise ProbeFailure(ProbeCode.SERVER_UNAVAILABLE) from None
            if any(ready):
                deadline.remaining()
                status = pq.PollingStatus(pg.connect_poll())
        deadline.remaining()
        pg.nonblocking = 1
        connection: Connection[tuple[Any, ...]] = Connection(pg)
        connection.autocommit = True
        return connection
    except BaseException:
        pg.finish()
        raise


class PostgresConnector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.POSTGRESQL,
        authentication=(Authentication.PASSWORD,),
        dependencies=("psycopg-binary",),
    )

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        with (
            self._connection(target, deadline) as connection,
            closing(connection.execute("SELECT 1")) as cursor,
        ):
            cursor.fetchone()

    def introspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> SchemaMetadata:
        return self.inspect(target, schema, deadline)[0]

    def inspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> tuple[SchemaMetadata, str | None]:
        with self._connection(target, deadline) as db, db.transaction():
            db.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            ).close()
            protected = (
                schema is not None
                and target.settings.tls is TlsVerification.FULL
                and acquire_barrier(db)
            )
            metadata = self.metadata(db, target, schema, deadline)
            return metadata, evidence(db, metadata) if protected else None

    @staticmethod
    def metadata(
        db: "Connection[tuple[Any, ...]]",
        target: ProbeInput,
        schema: str | None,
        deadline: Deadline,
    ) -> SchemaMetadata:
        from psycopg import Error

        assert target.settings.database is not None

        def read(query: str, values: tuple[object, ...]) -> Rows:
            deadline.remaining()
            try:
                with db.execute(query, values) as cursor:
                    return cursor.fetchall()
            except Error as error:
                if error.sqlstate == "42501":
                    raise ProbeFailure(ProbeCode.PERMISSION_DENIED) from None
                raise

        return read_metadata(
            read, POSTGRES_METADATA, target.settings.database, schema, deadline
        )

    @contextmanager
    def _connection(
        self, target: ProbeInput, deadline: Deadline
    ) -> Iterator["Connection[tuple[Any, ...]]"]:
        try:
            import psycopg
        except (ImportError, OSError):
            raise ProbeFailure(ProbeCode.DRIVER_MISSING) from None

        settings = target.settings
        if target.password is None:
            raise ProbeFailure(ProbeCode.PASSWORD_REQUIRED)
        assert (
            settings.host and settings.port and settings.database and settings.username
        )
        addresses = _resolve(settings.host, settings.port, deadline)
        timeout = deadline.remaining()
        try:
            conninfo = psycopg.conninfo.make_conninfo(
                host=",".join([settings.host] * len(addresses)),
                hostaddr=",".join(addresses),
                port=settings.port,
                dbname=settings.database,
                user=settings.username,
                password=target.password.get_secret_value(),
                sslmode="verify-full"
                if settings.tls is TlsVerification.FULL
                else "verify-ca",
                gssencmode="disable",
                require_auth="scram-sha-256,md5,password",
                options=(
                    "-c default_transaction_read_only=on -c search_path=pg_catalog "
                    f"-c statement_timeout={max(1, int(timeout * 1000))}"
                ),
            )
            with closing(_connect(conninfo, deadline)) as connection:
                deadline.remaining()
                yield connection
        except psycopg.Error as error:
            deadline.remaining()
            raise ProbeFailure(postgres_error(error.sqlstate, str(error))) from None

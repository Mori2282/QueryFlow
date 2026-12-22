import math
import socket
from contextlib import closing

from app.connections.domain import Authentication, ConnectionKind, TlsVerification
from app.connectors.domain import (
    ConnectorManifest,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)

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


class PostgresConnector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.POSTGRESQL,
        authentication=(Authentication.PASSWORD,),
        dependencies=("psycopg-binary",),
    )

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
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
        try:
            addresses = list(
                dict.fromkeys(
                    str(item[4][0])
                    for item in socket.getaddrinfo(
                        settings.host, settings.port, type=socket.SOCK_STREAM
                    )
                )
            )[:8]
        except socket.gaierror:
            raise ProbeFailure(ProbeCode.DNS_FAILED) from None
        if not addresses:
            raise ProbeFailure(ProbeCode.DNS_FAILED)
        timeout = deadline.remaining()
        try:
            with closing(
                psycopg.connect(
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
                    connect_timeout=max(2, math.ceil(timeout)),
                    options=f"-c default_transaction_read_only=on -c statement_timeout={max(1, int(timeout * 1000))}",
                    autocommit=True,
                )
            ) as connection:
                with closing(connection.execute("SELECT 1")) as cursor:
                    cursor.fetchone()
        except psycopg.Error as error:
            deadline.remaining()
            raise ProbeFailure(postgres_error(error.sqlstate, str(error))) from None

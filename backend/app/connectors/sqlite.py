import os
import sqlite3
import sys
from contextlib import closing

from app.connections.domain import Authentication, ConnectionKind
from app.connectors.domain import (
    ConnectorManifest,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)
from app.discovery.domain import SourceType
from app.discovery.file_sources import recognized
from app.discovery.local_files import LocalFiles, UnsafeLocalPath, file_identity


class SqliteConnector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.SQLITE,
        authentication=(Authentication.NONE,),
        dependencies=("sqlite3",),
    )

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        path = target.path
        if path is None or target.identity is None:
            raise ProbeFailure(ProbeCode.FILE_RESELECT)
        if sys.platform != "win32":
            raise ProbeFailure(ProbeCode.INCOMPATIBLE)
        try:
            with LocalFiles().stable_file(path) as stream:
                if file_identity(stream) != target.identity:
                    raise ProbeFailure(ProbeCode.FILE_CHANGED)
                if not recognized(stream, SourceType.SQLITE, path.suffix.casefold()):
                    raise ProbeFailure(ProbeCode.FILE_INVALID)
                # The read-only probe never opens or creates adjacent journal files.
                if any(
                    os.path.lexists(f"{path}{suffix}")
                    for suffix in ("-wal", "-shm", "-journal")
                ):
                    raise ProbeFailure(ProbeCode.FILE_UNAVAILABLE)
                with closing(
                    sqlite3.connect(
                        f"{path.as_uri()}?mode=ro&immutable=1",
                        uri=True,
                        timeout=deadline.remaining(),
                    )
                ) as connection:
                    connection.execute("PRAGMA query_only=ON")
                    connection.execute("PRAGMA trusted_schema=OFF")
                    connection.set_authorizer(self._authorize)
                    connection.set_progress_handler(
                        lambda: self._progress(deadline), 500
                    )
                    with closing(
                        connection.execute("SELECT name FROM sqlite_schema LIMIT 1")
                    ) as cursor:
                        cursor.fetchone()
        except FileNotFoundError:
            raise ProbeFailure(ProbeCode.FILE_MISSING) from None
        except UnsafeLocalPath:
            raise ProbeFailure(ProbeCode.FILE_CHANGED) from None
        except (OSError, sqlite3.OperationalError) as error:
            deadline.remaining()
            if getattr(error, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_NOTADB,
                sqlite3.SQLITE_CORRUPT,
            ):
                raise ProbeFailure(ProbeCode.FILE_INVALID) from None
            raise ProbeFailure(ProbeCode.FILE_UNAVAILABLE) from None
        except sqlite3.DatabaseError:
            raise ProbeFailure(ProbeCode.FILE_INVALID) from None

    @staticmethod
    def _progress(deadline: Deadline) -> int:
        try:
            deadline.remaining()
        except ProbeFailure:
            return 1
        return 0

    @staticmethod
    def _authorize(
        action: int,
        table: str | None,
        column: str | None,
        database: str | None,
        context: str | None,
    ) -> int:
        if action == sqlite3.SQLITE_SELECT or (
            action == sqlite3.SQLITE_READ
            and database == "main"
            and table in {"sqlite_master", "sqlite_schema"}
        ):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

import os
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from typing import Any, BinaryIO

from app.connections.domain import Authentication, ConnectionKind
from app.connectors.domain import (
    ConnectorManifest,
    Deadline,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
)
from app.connectors.metadata import (
    MAX_FIELDS,
    MAX_OBJECTS,
    ColumnMetadata,
    ColumnOrigin,
    ForeignKeyMetadata,
    IndexMetadata,
    KeyMetadata,
    RelationDependency,
    RelationKind,
    RelationMetadata,
    SchemaMetadata,
    visible_relationships,
)
from app.discovery.domain import SourceType
from app.discovery.file_sources import recognized
from app.discovery.local_files import LocalFiles, UnsafeLocalPath, file_identity

COLUMN_ORIGINS = {
    0: ColumnOrigin.STORED,
    2: ColumnOrigin.COMPUTED,
    3: ColumnOrigin.COMPUTED,
}
MAX_EXECUTABLE_FILE = 64 * 1024 * 1024


def sqlite_evidence(stream: BinaryIO, deadline: Deadline) -> str | None:
    if os.fstat(stream.fileno()).st_size > MAX_EXECUTABLE_FILE:
        return None
    stream.seek(18)
    if stream.read(2) != b"\x01\x01":
        return None
    stream.seek(0)
    digest = sha256()
    for chunk in iter(lambda: stream.read(64 * 1024), b""):
        deadline.remaining()
        digest.update(chunk)
    return digest.hexdigest()


class SqliteConnector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.SQLITE,
        authentication=(Authentication.NONE,),
        dependencies=("sqlite3",),
    )

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        with (
            self.checked_connection(target, deadline) as connection,
            closing(
                connection.execute("SELECT name FROM sqlite_schema LIMIT 1")
            ) as cursor,
        ):
            cursor.fetchone()

    def introspect(
        self,
        target: ProbeInput,
        schema: str | None,
        deadline: Deadline,
        *,
        capture: Callable[[BinaryIO], None] | None = None,
    ) -> SchemaMetadata:
        if schema not in {None, "main"}:
            raise ProbeFailure(ProbeCode.PERMISSION_DENIED)
        relations: list[RelationMetadata] = []
        partial = False
        with self.checked_connection(
            target, deadline, metadata=True, capture=capture
        ) as connection:
            if schema is not None:
                with closing(connection.execute("PRAGMA main.table_list")) as cursor:
                    for _, name, kind, _, without_rowid, strict in cursor:
                        deadline.remaining()
                        if kind not in {"table", "view"} or name.startswith("sqlite_"):
                            continue
                        if len(relations) >= MAX_OBJECTS:
                            partial = True
                            break
                        try:
                            relation, limited = self._describe(
                                connection, name, kind, bool(without_rowid or strict)
                            )
                        except (sqlite3.OperationalError, ValueError):
                            deadline.remaining()
                            partial = True
                            continue
                        relations.append(relation)
                        partial = partial or limited
        return visible_relationships(
            SchemaMetadata(
                database="main",
                schemas=("main",),
                schema_name=schema,
                relations=tuple(sorted(relations, key=lambda relation: relation.name)),
                partial=partial,
            )
        )

    @staticmethod
    def _describe(
        connection: sqlite3.Connection, name: str, kind: str, strict: bool
    ) -> tuple[RelationMetadata, bool]:
        partial = False

        def pragma(
            operation: str, subject: str, *, complete: bool = False
        ) -> list[tuple[Any, ...]]:
            nonlocal partial
            quoted = "'" + subject.replace("'", "''") + "'"
            with closing(
                connection.execute(f"PRAGMA main.{operation}({quoted})")
            ) as cursor:
                rows = cursor.fetchmany(MAX_FIELDS + 1)
            if len(rows) > MAX_FIELDS:
                partial = True
                if complete:
                    return []
            return rows[:MAX_FIELDS]

        fields = pragma("table_xinfo", name)
        primary = (
            sorted((order, column) for _, column, _, _, _, order, _ in fields if order)
            if not partial
            else []
        )
        index_rows = pragma("index_list", name) if kind == "table" else []
        rowid_alias = (
            bool(primary)
            and not partial
            and kind == "table"
            and not any(row[3] == "pk" for row in index_rows)
        )
        columns = tuple(
            ColumnMetadata(
                name=column,
                data_type=datatype[:256],
                nullable=not (
                    not_null
                    or (strict and order)
                    or (rowid_alias and order and datatype.upper() == "INTEGER")
                ),
                comment=None,
                origin=COLUMN_ORIGINS.get(hidden, ColumnOrigin.UNKNOWN),
            )
            for _, column, datatype, not_null, _, order, hidden in fields
            if hidden != 1
        )
        keys: list[KeyMetadata] = []
        indexes: list[IndexMetadata] = []
        foreign: dict[int, list[tuple[Any, ...]]] = {}
        if kind == "table":
            for _, index, unique, origin, filtered in index_rows:
                parts = [
                    row for row in pragma("index_xinfo", index, complete=True) if row[5]
                ]
                if not parts:
                    continue
                members = tuple(row[2] for row in parts if row[2] is not None)
                indexes.append(
                    IndexMetadata(
                        name=index,
                        columns=members,
                        unique=bool(unique),
                        partial=bool(filtered),
                        expression=any(row[2] is None for row in parts),
                    )
                )
                if origin == "u":
                    keys.append(KeyMetadata(name=None, columns=members))
            for row in pragma("foreign_key_list", name, complete=True):
                foreign.setdefault(row[0], []).append(row)
        links = tuple(
            ForeignKeyMetadata(
                name=None,
                columns=tuple(row[3] for row in rows),
                target=rows[0][2],
                target_columns=tuple(row[4] for row in rows if row[4] is not None),
            )
            for rows in foreign.values()
        )
        return RelationMetadata(
            name=name,
            kind=RelationKind(kind),
            comment=None,
            columns=columns,
            primary_key=KeyMetadata(
                name=None, columns=tuple(column for _, column in primary)
            )
            if primary
            else None,
            unique_keys=tuple(keys),
            foreign_keys=links,
            indexes=tuple(indexes),
            dependency=RelationDependency.STANDALONE
            if kind == "table"
            else RelationDependency.INDIRECT,
        ), partial

    @contextmanager
    def checked_connection(
        self,
        target: ProbeInput,
        deadline: Deadline,
        *,
        metadata: bool = False,
        capture: Callable[[BinaryIO], None] | None = None,
        opening: Deadline | None = None,
    ) -> Iterator[sqlite3.Connection]:
        path = target.path
        if path is None or target.identity is None:
            raise ProbeFailure(ProbeCode.FILE_RESELECT)
        if sys.platform != "win32":
            raise ProbeFailure(ProbeCode.INCOMPATIBLE)
        opening = opening or deadline
        try:
            opening.remaining()
            with LocalFiles().stable_file(path) as stream:
                opening.remaining()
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
                        timeout=opening.remaining(),
                    )
                ) as connection:
                    opening.remaining()
                    if capture is not None:
                        capture(stream)
                    connection.execute("PRAGMA query_only=ON")
                    connection.execute("PRAGMA trusted_schema=OFF")
                    connection.set_authorizer(
                        self._authorize_metadata if metadata else self._authorize
                    )
                    connection.set_progress_handler(
                        lambda: self._progress(deadline), 500
                    )
                    yield connection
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
    def _authorize_metadata(
        action: int,
        table: str | None,
        column: str | None,
        database: str | None,
        context: str | None,
    ) -> int:
        if (
            action == sqlite3.SQLITE_PRAGMA
            and database == "main"
            and table
            in {
                "table_list",
                "table_xinfo",
                "index_list",
                "index_xinfo",
                "foreign_key_list",
            }
        ):
            return sqlite3.SQLITE_OK
        return SqliteConnector._authorize(action, table, column, database, context)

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

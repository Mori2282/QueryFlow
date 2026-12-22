from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import (
    Boolean,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
    select,
)
from sqlalchemy.engine import Connection, RowMapping
from sqlalchemy.exc import SQLAlchemyError

from app.connections.domain import ConnectionProfile, ConnectionState, ProfileSettings
from app.storage import SettingsStore, StorageUnavailable

MAX_PROFILES = 100
profiles = Table(
    "connection_profiles",
    MetaData(),
    Column("id", String(36), primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("configuration", Text, nullable=False),
    Column("file_path", Text),
    Column("file_identity", Text),
    Column("credential_managed", Boolean, nullable=False),
)


class ProfileNotFound(Exception):
    pass


class ProfileConflict(Exception):
    pass


class ProfileLimit(Exception):
    pass


@dataclass(frozen=True)
class StoredProfile:
    profile: ConnectionProfile
    path: Path | None = field(repr=False)
    identity: str | None = field(repr=False)
    credential_managed: bool


def from_row(row: RowMapping) -> StoredProfile:
    path = Path(row["file_path"]) if row["file_path"] is not None else None
    return StoredProfile(
        ConnectionProfile(
            id=UUID(row["id"]),
            revision=row["revision"],
            settings=ProfileSettings.model_validate_json(row["configuration"]),
            file_name=path.name if path else None,
            state=ConnectionState.UNVERIFIED,
        ),
        path,
        row["file_identity"],
        row["credential_managed"],
    )


class ProfileRepository:
    def __init__(self, storage: SettingsStore) -> None:
        self.storage = storage

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[Connection]:
        if not self.storage.ready:
            raise StorageUnavailable("Application storage is unavailable")
        try:
            with self.storage.engine.begin() as connection:
                if write:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                yield connection
        except (SQLAlchemyError, ValidationError, ValueError) as error:
            raise StorageUnavailable("Could not access connection profiles") from error

    def _get(self, connection: Connection, id: UUID) -> StoredProfile:
        row = (
            connection.execute(select(profiles).where(profiles.c.id == str(id)))
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise ProfileNotFound
        return from_row(row)

    def get(self, id: UUID) -> StoredProfile:
        with self._transaction() as connection:
            return self._get(connection, id)

    def list(self) -> list[StoredProfile]:
        with self._transaction() as connection:
            rows = connection.execute(
                select(profiles).order_by(profiles.c.id).limit(MAX_PROFILES)
            ).mappings()
            return [from_row(row) for row in rows]

    def create(
        self, settings: ProfileSettings, path: Path | None, identity: str | None
    ) -> StoredProfile:
        id = uuid4()
        with self._transaction(write=True) as connection:
            if (
                connection.execute(
                    select(func.count()).select_from(profiles)
                ).scalar_one()
                >= MAX_PROFILES
            ):
                raise ProfileLimit
            connection.execute(
                profiles.insert().values(
                    id=str(id),
                    revision=1,
                    configuration=settings.model_dump_json(),
                    file_path=str(path) if path is not None else None,
                    file_identity=identity,
                    credential_managed=False,
                )
            )
            return self._get(connection, id)

    def update(
        self,
        id: UUID,
        revision: int,
        settings: ProfileSettings,
        path: Path | None,
        identity: str | None,
    ) -> StoredProfile:
        with self._transaction(write=True) as connection:
            current = self._get(connection, id)
            if (
                current.profile.revision != revision
                or current.profile.settings.kind != settings.kind
            ):
                raise ProfileConflict
            connection.execute(
                profiles.update()
                .where(profiles.c.id == str(id))
                .values(
                    revision=revision + 1,
                    configuration=settings.model_dump_json(),
                    file_path=str(path) if path is not None else None,
                    file_identity=identity,
                )
            )
            return self._get(connection, id)

    def delete(self, id: UUID, revision: int) -> None:
        with self._transaction(write=True) as connection:
            if self._get(connection, id).profile.revision != revision:
                raise ProfileConflict
            connection.execute(profiles.delete().where(profiles.c.id == str(id)))

    def mark_credential(self, id: UUID, revision: int, managed: bool) -> None:
        with self._transaction(write=True) as connection:
            if self._get(connection, id).profile.revision != revision:
                raise ProfileConflict
            connection.execute(
                profiles.update()
                .where(profiles.c.id == str(id))
                .values(credential_managed=managed)
            )

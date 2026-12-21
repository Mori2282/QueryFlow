import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from app.connections.domain import (
    ConnectionKind,
    ConnectionProfile,
    ProfileInput,
    ProfileUpdate,
)
from app.connections.repository import ProfileConflict, ProfileRepository, StoredProfile
from app.discovery.domain import SourceType
from app.discovery.file_sources import FORMATS, recognized
from app.discovery.local_files import LocalFiles, normalized_local_path

FILE_GRANT_SECONDS = 600
MAX_FILE_GRANTS = 16


class FileSelectionRequired(Exception):
    pass


class InvalidSqliteFile(Exception):
    pass


class ConnectionFileChoice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    file_name: str


@dataclass(frozen=True)
class FileGrant:
    path: Path = field(repr=False)
    expires: float


def verify_sqlite(path: Path) -> Path:
    if (
        sys.platform != "win32"
        or FORMATS.get(path.suffix.casefold()) != SourceType.SQLITE
    ):
        raise InvalidSqliteFile
    try:
        target = normalized_local_path(path)
        with LocalFiles().open(target) as file:
            if recognized(file, SourceType.SQLITE, target.suffix.casefold()):
                return target
    except (OSError, ValueError, UnicodeError):
        raise InvalidSqliteFile from None
    raise InvalidSqliteFile


class ConnectionManager:
    def __init__(
        self,
        repository: ProfileRepository,
        *,
        verify_file: Callable[[Path], Path] = verify_sqlite,
    ) -> None:
        self.repository = repository
        self._lock = RLock()
        self._files: dict[UUID, FileGrant] = {}
        self._verify_file = verify_file

    def select_file(self, path: Path) -> ConnectionFileChoice:
        verified = self._verify_file(path)
        with self._lock:
            if len(self._files) >= MAX_FILE_GRANTS:
                del self._files[next(iter(self._files))]
            id = uuid4()
            self._files[id] = FileGrant(verified, monotonic() + FILE_GRANT_SECONDS)
        return ConnectionFileChoice(id=id, file_name=verified.name)

    def _file_for(
        self, value: ProfileInput, previous: Path | None = None
    ) -> Path | None:
        if value.settings.kind is not ConnectionKind.SQLITE:
            return None
        id = value.file_selection_id
        if id is not None:
            grant = self._files.get(id)
            if grant is not None and grant.expires >= monotonic():
                return self._verify_file(grant.path)
        elif previous is not None:
            return previous
        raise FileSelectionRequired

    def _current(self, id: UUID, revision: int) -> StoredProfile:
        current = self.repository.get(id)
        if current.profile.revision != revision:
            raise ProfileConflict
        return current

    def list(self) -> list[ConnectionProfile]:
        return sorted(
            (row.profile for row in self.repository.list()),
            key=lambda profile: (profile.settings.name.casefold(), profile.id),
        )

    def create(self, value: ProfileInput) -> ConnectionProfile:
        with self._lock:
            return self.repository.create(value.settings, self._file_for(value)).profile

    def update(self, id: UUID, value: ProfileUpdate) -> ConnectionProfile:
        with self._lock:
            previous = self._current(id, value.revision)
            if previous.profile.settings.kind != value.settings.kind:
                raise ProfileConflict
            return self.repository.update(
                id, value.revision, value.settings, self._file_for(value, previous.path)
            ).profile

    def delete(self, id: UUID, revision: int) -> None:
        with self._lock:
            self.repository.delete(id, revision)

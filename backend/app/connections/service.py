import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, SecretStr

from app.connections.credentials import (
    CredentialInput,
    CredentialNotRequired,
    CredentialState,
    CredentialStatus,
    CredentialStorage,
    CredentialStore,
    CredentialUnavailable,
    WindowsCredentialStore,
)
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ConnectionProfile,
    ProfileInput,
    ProfileUpdate,
)
from app.connections.repository import ProfileConflict, ProfileRepository, StoredProfile
from app.discovery.domain import SourceType
from app.discovery.file_sources import FORMATS, recognized
from app.discovery.local_files import LocalFiles, file_identity, normalized_local_path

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
    identity: str = field(repr=False)
    expires: float


type ProbeVersion = tuple[int, int, int | None]


@dataclass(frozen=True)
class ProbeAccess:
    record: StoredProfile
    version: ProbeVersion
    password: SecretStr | None = field(repr=False)
    credential_unavailable: bool


def verify_sqlite(path: Path) -> tuple[Path, str]:
    if (
        sys.platform != "win32"
        or FORMATS.get(path.suffix.casefold()) != SourceType.SQLITE
    ):
        raise InvalidSqliteFile
    try:
        target = normalized_local_path(path)
        with LocalFiles().open(target) as file:
            if recognized(file, SourceType.SQLITE, target.suffix.casefold()):
                return target, file_identity(file)
    except (OSError, ValueError, UnicodeError):
        raise InvalidSqliteFile from None
    raise InvalidSqliteFile


class ConnectionManager:
    def __init__(
        self,
        repository: ProfileRepository,
        *,
        verify_file: Callable[[Path], tuple[Path, str]] = verify_sqlite,
        credentials: CredentialStore | None = None,
    ) -> None:
        self.repository = repository
        self._lock = RLock()
        self._files: dict[UUID, FileGrant] = {}
        self._verify_file = verify_file
        self._credentials = (
            credentials if credentials is not None else WindowsCredentialStore()
        )
        self._session: dict[UUID, SecretStr] = {}
        self._credential_versions: dict[UUID, int] = {}

    def select_file(self, path: Path) -> ConnectionFileChoice:
        verified, identity = self._verify_file(path)
        with self._lock:
            if len(self._files) >= MAX_FILE_GRANTS:
                del self._files[next(iter(self._files))]
            id = uuid4()
            self._files[id] = FileGrant(
                verified, identity, monotonic() + FILE_GRANT_SECONDS
            )
        return ConnectionFileChoice(id=id, file_name=verified.name)

    def _file_for(
        self, value: ProfileInput, previous: StoredProfile | None = None
    ) -> tuple[Path | None, str | None]:
        if value.settings.kind is not ConnectionKind.SQLITE:
            return None, None
        id = value.file_selection_id
        if id is not None:
            grant = self._files.get(id)
            if grant is not None and grant.expires >= monotonic():
                verified, identity = self._verify_file(grant.path)
                if identity == grant.identity:
                    return verified, identity
        elif previous is not None and previous.path is not None:
            return previous.path, previous.identity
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
            return self.repository.create(
                value.settings, *self._file_for(value)
            ).profile

    def update(self, id: UUID, value: ProfileUpdate) -> ConnectionProfile:
        with self._lock:
            previous = self._current(id, value.revision)
            if previous.profile.settings.kind != value.settings.kind:
                raise ProfileConflict
            choice = self._file_for(value, previous)
            if (
                previous.profile.settings.credential_scope()
                != value.settings.credential_scope()
            ):
                self._forget(previous)
            return self.repository.update(
                id, value.revision, value.settings, *choice
            ).profile

    def delete(self, id: UUID, revision: int) -> None:
        with self._lock:
            self._forget(self._current(id, revision))
            self.repository.delete(id, revision)
            self._credential_versions.pop(id, None)

    def _probe_version(self, current: StoredProfile) -> ProbeVersion:
        id = current.profile.id
        external = None
        if current.credential_managed and id not in self._session:
            try:
                external = self._credentials.version(id)
            except CredentialUnavailable:
                external = -1
        return current.profile.revision, self._credential_versions.get(id, 0), external

    def probe_version(self, id: UUID) -> ProbeVersion:
        with self._lock:
            return self._probe_version(self.repository.get(id))

    def prepare_probe(self, id: UUID, revision: int) -> ProbeAccess:
        with self._lock:
            current = self._current(id, revision)
            version = self._probe_version(current)
            password = None
            unavailable = version[2] == -1
            if (
                current.profile.settings.auth is Authentication.PASSWORD
                and not unavailable
            ):
                password = self._session.get(id)
                if password is None and current.credential_managed:
                    try:
                        password = self._credentials.read(id)
                    except CredentialUnavailable:
                        unavailable = True
            return ProbeAccess(current, version, password, unavailable)

    def credential_state(self, id: UUID) -> CredentialState:
        with self._lock:
            current = self.repository.get(id)
            status = CredentialStatus.NOT_REQUIRED
            if current.profile.settings.auth is Authentication.PASSWORD:
                status = CredentialStatus.MISSING
                if id in self._session:
                    status = CredentialStatus.SESSION
                elif current.credential_managed:
                    try:
                        if self._credentials.contains(id):
                            status = CredentialStatus.STORED
                    except CredentialUnavailable:
                        status = CredentialStatus.UNAVAILABLE
            return CredentialState(status=status)

    def set_credential(self, id: UUID, value: CredentialInput) -> CredentialState:
        with self._lock:
            current = self._current(id, value.revision)
            if current.profile.settings.auth is not Authentication.PASSWORD:
                raise CredentialNotRequired
            self._advance_credential(id)
            if value.storage is CredentialStorage.SESSION:
                self._session[id] = value.password
                return CredentialState(status=CredentialStatus.SESSION)
            if not current.credential_managed:
                self.repository.mark_credential(id, value.revision, True)
            self._credentials.save(id, value.password)
            self._session.pop(id, None)
            return CredentialState(status=CredentialStatus.STORED)

    def _forget(self, current: StoredProfile) -> None:
        id = current.profile.id
        self._advance_credential(id)
        if current.credential_managed:
            self._credentials.delete(id)
            self.repository.mark_credential(id, current.profile.revision, False)
        self._session.pop(id, None)

    def _advance_credential(self, id: UUID) -> None:
        self._credential_versions[id] = self._credential_versions.get(id, 0) + 1

    def clear_credential(self, id: UUID, revision: int) -> CredentialState:
        with self._lock:
            current = self._current(id, revision)
            self._forget(current)
            return self.credential_state(id)

    def close(self) -> None:
        with self._lock:
            self._session.clear()
            self._files.clear()
            self._credential_versions.clear()

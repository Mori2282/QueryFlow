import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr, ValidationError

from app.connections.credentials import (
    CredentialInput,
    CredentialStatus,
    CredentialStorage,
    CredentialUnavailable,
    WindowsCredentialStore,
)
from app.connections.domain import ProfileInput, ProfileSettings, ProfileUpdate
from app.connections.repository import ProfileConflict, ProfileRepository
from app.connections.service import ConnectionManager
from app.connectors.domain import ProbeCode
from app.connectors.jobs import ProbeJobs, ProbeStatus
from app.storage import SettingsStore

SYNTHETIC = "fixture-secret-я"


class Vault:
    def __init__(self) -> None:
        self.stored: dict[UUID, SecretStr] = {}
        self.available = True

    def contains(self, id: UUID) -> bool:
        if not self.available:
            raise CredentialUnavailable
        return id in self.stored

    def read(self, id: UUID) -> SecretStr | None:
        if not self.available:
            raise CredentialUnavailable
        return self.stored.get(id)

    def version(self, id: UUID) -> int | None:
        return 1 if self.contains(id) else None

    def save(self, id: UUID, password: SecretStr) -> None:
        if not self.available:
            raise CredentialUnavailable
        self.stored[id] = password

    def delete(self, id: UUID) -> None:
        if not self.available:
            raise CredentialUnavailable
        self.stored.pop(id, None)


def settings(host: str = "example.invalid") -> ProfileSettings:
    return ProfileSettings.model_validate(
        {
            "kind": "postgresql",
            "name": "Demo",
            "host": host,
            "port": 5432,
            "database": "inventory",
            "username": "reader",
            "auth": "password",
            "tls": "full",
            "timeout_seconds": 5,
        }
    )


def secret(mode: CredentialStorage = CredentialStorage.WINDOWS) -> CredentialInput:
    return CredentialInput(revision=1, password=SecretStr(SYNTHETIC), storage=mode)


def test_probe_reports_unavailable_windows_credentials(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    vault = Vault()
    manager = ConnectionManager(ProfileRepository(store), credentials=vault)
    jobs = ProbeJobs(manager)
    try:
        profile = manager.create(ProfileInput(settings=settings()))
        manager.set_credential(profile.id, secret())
        vault.available = False
        probe = jobs.start(profile.id, profile.revision)
        assert probe.status is ProbeStatus.FINISHED
        assert probe.result is not None
        assert probe.result.code is ProbeCode.CREDENTIAL_STORE_UNAVAILABLE
        assert probe.result.elapsed_ms == 0
    finally:
        jobs.close()
        manager.close()
        store.close()


def test_secret_is_scoped_outside_sqlite_and_removed_on_retarget_or_delete(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    vault = Vault()
    repository = ProfileRepository(store)
    manager = ConnectionManager(repository, credentials=vault)
    try:
        profile = manager.create(ProfileInput(settings=settings()))
        assert (
            manager.set_credential(profile.id, secret()).status
            is CredentialStatus.STORED
        )
        assert repr(secret()).find(SYNTHETIC) == -1
        assert SYNTHETIC.encode() not in store.path.read_bytes()
        manager.close()
        manager = ConnectionManager(repository, credentials=vault)
        assert manager.credential_state(profile.id).status is CredentialStatus.STORED
        renamed = manager.update(
            profile.id,
            ProfileUpdate(
                revision=1, settings=settings().model_copy(update={"name": "New label"})
            ),
        )
        assert manager.credential_state(profile.id).status is CredentialStatus.STORED
        with pytest.raises(ProfileConflict):
            manager.set_credential(profile.id, secret())
        revised = manager.update(
            profile.id,
            ProfileUpdate(
                revision=renamed.revision, settings=settings("other.invalid")
            ),
        )
        assert manager.credential_state(profile.id).status is CredentialStatus.MISSING
        assert profile.id not in vault.stored
        manager.set_credential(
            profile.id, secret().model_copy(update={"revision": revised.revision})
        )
        manager.delete(profile.id, revised.revision)
        assert profile.id not in vault.stored
    finally:
        manager.close()
        store.close()


def test_vault_failure_keeps_profile_and_requires_explicit_session_mode(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    vault = Vault()
    repository = ProfileRepository(store)
    manager = ConnectionManager(repository, credentials=vault)
    try:
        profile = manager.create(ProfileInput(settings=settings()))
        vault.available = False
        with pytest.raises(CredentialUnavailable):
            manager.set_credential(profile.id, secret())
        assert (
            manager.credential_state(profile.id).status is CredentialStatus.UNAVAILABLE
        )
        assert (
            manager.set_credential(profile.id, secret(CredentialStorage.SESSION)).status
            is CredentialStatus.SESSION
        )
        with pytest.raises(CredentialUnavailable):
            manager.delete(profile.id, 1)
        assert manager.list() == [profile]
        manager.close()
        assert (
            manager.credential_state(profile.id).status is CredentialStatus.UNAVAILABLE
        )
        vault.available = True
        assert (
            manager.clear_credential(profile.id, 1).status is CredentialStatus.MISSING
        )
        manager.delete(profile.id, 1)
    finally:
        manager.close()
        store.close()


@pytest.mark.parametrize("value", ["", "a" * 513, "a\0b", "\ud800"])
def test_secret_limits(value: str) -> None:
    with pytest.raises(ValidationError):
        CredentialInput.model_validate(
            {"revision": 1, "password": value, "storage": "session"}
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_windows_vault_round_trip_uses_a_disposable_target() -> None:
    vault = WindowsCredentialStore()
    id = uuid4()
    assert not vault.contains(id)
    try:
        vault.save(id, SecretStr(SYNTHETIC))
        assert WindowsCredentialStore().contains(id)
        assert WindowsCredentialStore().read(id) == SecretStr(SYNTHETIC)
        vault.save(id, SecretStr("replacement"))
        assert vault.contains(id)
    finally:
        vault.delete(id)
    assert not vault.contains(id)
    vault.delete(id)

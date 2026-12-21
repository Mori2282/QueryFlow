import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config

from app.api.contracts import SettingsPatch
from app.connections.domain import ProfileInput, ProfileSettings, ProfileUpdate
from app.connections.repository import (
    ProfileConflict,
    ProfileLimit,
    ProfileNotFound,
    ProfileRepository,
)
from app.connections.service import (
    ConnectionManager,
    FileSelectionRequired,
    InvalidSqliteFile,
)
from app.storage import SettingsStore, StorageUnavailable


def postgres(name: str = "Warehouse") -> ProfileSettings:
    return ProfileSettings.model_validate(
        {
            "kind": "postgresql",
            "name": name,
            "host": "db.example",
            "port": 5432,
            "database": "inventory",
            "username": "reader",
            "auth": "password",
            "tls": "full",
            "timeout_seconds": 5,
        }
    )


def sqlite_settings() -> ProfileSettings:
    return ProfileSettings.model_validate(
        {
            "kind": "sqlite",
            "name": "Sample",
            "auth": "none",
            "tls": "none",
            "timeout_seconds": 5,
        }
    )


def test_upgrade_profiles_and_settings_survive_reopen(tmp_path: Path) -> None:
    initial = SettingsStore(tmp_path)
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "app" / "migrations")
    )
    with initial.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0004_startup_effects")
        connection.exec_driver_sql("UPDATE app_settings SET locale='en', theme='dark'")
    initial.migrate()
    profile = ConnectionManager(ProfileRepository(initial)).create(
        ProfileInput(settings=postgres())
    )
    initial.close()

    (backup,) = tmp_path.glob("queryflow-before-migration-*.sqlite3")
    with closing(sqlite3.connect(backup)) as connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0004_startup_effects",)
        assert (
            connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='connection_profiles'"
            ).fetchone()
            is None
        )

    reopened = SettingsStore(tmp_path)
    try:
        reopened.migrate()
        manager = ConnectionManager(ProfileRepository(reopened))
        assert manager.list() == [profile]
        assert reopened.access(SettingsPatch()).locale == "en"
        assert reopened.access().theme == "dark"
        updated = manager.update(
            profile.id, ProfileUpdate(settings=postgres("Renamed"), revision=1)
        )
        assert updated.revision == 2
        assert updated.settings.name == "Renamed"
        with pytest.raises(ProfileConflict):
            manager.update(profile.id, ProfileUpdate(settings=postgres(), revision=1))
        with pytest.raises(ProfileConflict):
            manager.delete(profile.id, 1)
        manager.delete(profile.id, 2)
        assert manager.list() == []
        with pytest.raises(ProfileNotFound):
            manager.delete(profile.id, 2)
    finally:
        reopened.close()


def test_storage_unavailable_and_profile_count_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SettingsStore(tmp_path)
    manager = ConnectionManager(ProfileRepository(store))
    with pytest.raises(StorageUnavailable):
        manager.list()
    try:
        store.migrate()
        monkeypatch.setattr("app.connections.repository.MAX_PROFILES", 1)
        manager.create(ProfileInput(settings=postgres()))
        with pytest.raises(ProfileLimit):
            manager.create(ProfileInput(settings=postgres("Another")))
    finally:
        store.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Native local file handling")
def test_sqlite_file_is_confirmed_and_revalidated(tmp_path: Path) -> None:
    file = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(file)) as connection:
        connection.execute("CREATE TABLE sample (id INTEGER)")
    store = SettingsStore(tmp_path / "app-data")
    try:
        store.migrate()
        manager = ConnectionManager(ProfileRepository(store))
        settings = sqlite_settings()
        with pytest.raises(FileSelectionRequired):
            manager.create(ProfileInput(settings=settings, file_selection_id=uuid4()))
        choice = manager.select_file(file)
        assert choice.file_name == "source.sqlite"
        assert str(tmp_path) not in choice.model_dump_json()
        profile = manager.create(
            ProfileInput(settings=settings, file_selection_id=choice.id)
        )
        assert profile.file_name == choice.file_name
        assert str(tmp_path) not in profile.model_dump_json()
        assert (
            manager.update(
                profile.id, ProfileUpdate(settings=settings, revision=1)
            ).file_name
            == choice.file_name
        )
        file.unlink()
        with pytest.raises(InvalidSqliteFile):
            manager.create(ProfileInput(settings=settings, file_selection_id=choice.id))
        file.write_text("invalid database")
        with pytest.raises(InvalidSqliteFile):
            manager.select_file(file)
    finally:
        store.close()

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from fastapi.testclient import TestClient

from app.api.contracts import DEFAULT_APPEARANCE
from app.main import create_app
from app.storage import SettingsStore, StorageUnavailable

TOKEN = "a" * 64
PORT = 53102
SETTINGS = "/api/v1/settings"
SYSTEM = "/api/v1/system/info"
DEFAULT_PROFILE = DEFAULT_APPEARANCE.model_dump(mode="json")


def client(directory: Path, token: str = TOKEN) -> TestClient:
    app = create_app(token=TOKEN, port=PORT, data_dir=directory, app_version="1.2.3")
    return TestClient(
        app,
        base_url=f"http://127.0.0.1:{PORT}",
        headers={"Authorization": f"Bearer {token}"},
    )


def test_settings_partial_update_persists_across_restarts(tmp_path: Path) -> None:
    with client(tmp_path) as api:
        info = api.get(SYSTEM)
        assert info.json()["app_version"] == "1.2.3"
        assert info.json()["api_version"] == "1"
        assert info.json()["storage"] == "ready"
        first = api.get(SETTINGS)
        assert first.json() == {
            "theme": "system",
            "locale": "ru",
            "onboarding_completed": False,
            "appearance": DEFAULT_PROFILE,
            "startup_effects": True,
        }
        assert UUID(first.headers["X-Request-ID"]) != UUID(info.headers["X-Request-ID"])
        patch = api.patch(SETTINGS, json={"locale": "en"})
        assert patch.status_code == 200
        assert patch.json() == {
            "theme": "system",
            "locale": "en",
            "onboarding_completed": False,
            "appearance": DEFAULT_PROFILE,
            "startup_effects": True,
        }
        assert api.patch(SETTINGS, json={"onboarding_completed": True}).json()[
            "onboarding_completed"
        ]
        expected = {
            "theme": "dark",
            "locale": "en",
            "onboarding_completed": True,
            "appearance": DEFAULT_PROFILE,
            "startup_effects": True,
        }
        assert api.patch(SETTINGS, json={"theme": "dark"}).json() == expected
        assert api.patch(SETTINGS, json={}).json() == expected
    with client(tmp_path) as api:
        assert api.get(SETTINGS).json() == expected
    with closing(sqlite3.connect(tmp_path / "queryflow.sqlite3")) as connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchall() == [("0006_sqlite_file_identity",)]
        assert connection.execute(
            "SELECT theme, locale, onboarding_completed FROM app_settings"
        ).fetchall() == [("dark", "en", 1)]


def test_onboarding_migration_preserves_existing_preferences(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path)
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "app" / "migrations")
    )
    with store.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001_settings")
        connection.exec_driver_sql(
            "UPDATE app_settings SET theme = 'dark', locale = 'en'"
        )
    store.migrate()
    assert store.access().model_dump(mode="json") == {
        "theme": "dark",
        "locale": "en",
        "onboarding_completed": False,
        "appearance": DEFAULT_PROFILE,
        "startup_effects": True,
    }
    store.close()
    assert len(list(tmp_path.glob("queryflow-before-migration-*.sqlite3"))) == 1


@pytest.mark.parametrize(
    "patch",
    [
        {"theme": "secret-value"},
        {"locale": None},
        {"unexpected-secret-field": True},
        {"onboarding_completed": "true"},
        {"appearance": None},
        {"startup_effects": "false"},
        {"startup_effects": None},
        {"appearance": {"accent": "#ffeeff"}},
        {"appearance": {**DEFAULT_PROFILE, "accent": "secret-value"}},
        {"appearance": {**DEFAULT_PROFILE, "opacity": 75}},
        {"appearance": {**DEFAULT_PROFILE, "blur": 21}},
        {"appearance": {**DEFAULT_PROFILE, "radius": 14.5}},
        {"appearance": {**DEFAULT_PROFILE, "speed": "100"}},
        {"appearance": {**DEFAULT_PROFILE, "ambient": "true"}},
        {"appearance": {**DEFAULT_PROFILE, "density": "other"}},
    ],
)
def test_invalid_patch_is_sanitized(tmp_path: Path, patch: dict[str, object]) -> None:
    with client(tmp_path) as api:
        response = api.patch(SETTINGS, json=patch)
        assert response.status_code == 422
        error = response.json()
        assert set(error) == {"code", "message", "details", "request_id", "retryable"}
        assert error["code"] == "validation_error"
        assert str(UUID(error["request_id"])) == response.headers["X-Request-ID"]
        assert "secret" not in response.text
        assert api.get(SETTINGS).json() == {
            "theme": "system",
            "locale": "ru",
            "onboarding_completed": False,
            "appearance": DEFAULT_PROFILE,
            "startup_effects": True,
        }


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/health"), ("GET", SYSTEM), ("GET", SETTINGS), ("PATCH", SETTINGS)],
)
def test_every_endpoint_requires_authorization(
    tmp_path: Path, method: str, path: str
) -> None:
    with client(tmp_path, token="wrong") as api:
        response = api.request(method, path)
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"
        assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_corrupt_storage_is_preserved_and_available_as_diagnostic(
    tmp_path: Path,
) -> None:
    database = tmp_path / "queryflow.sqlite3"
    database.write_bytes(b"corrupt")
    with client(tmp_path) as api:
        assert api.get("/health").json() == {"status": "ok"}
        assert api.get(SYSTEM).json()["storage"] == "unavailable"
        response = api.get(SETTINGS)
        assert response.status_code == 503
        assert response.json()["code"] == "storage_unavailable"
        assert str(tmp_path) not in response.text
    assert database.read_bytes() == b"corrupt"


def test_failed_upgrade_rolls_back_ddl_and_preserves_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    store.close()
    monkeypatch.setattr(ScriptDirectory, "get_current_head", lambda _: "next")

    def fail(config: Config, _: str) -> None:
        config.attributes["connection"].exec_driver_sql(
            "CREATE TABLE partial (id INTEGER)"
        )
        raise CommandError("test migration failure")

    monkeypatch.setattr(command, "upgrade", fail)
    with pytest.raises(StorageUnavailable):
        store.migrate()
    backups = list(tmp_path.glob("queryflow-before-migration-*.sqlite3"))
    assert len(backups) == 1
    for path in [store.path, backups[0]]:
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone() == ("0006_sqlite_file_identity",)
            assert (
                connection.execute(
                    "SELECT name FROM sqlite_schema WHERE name = 'partial'"
                ).fetchone()
                is None
            )


def test_openapi_only_exposes_callable_operations(tmp_path: Path) -> None:
    app = create_app(token=TOKEN, port=PORT, data_dir=tmp_path, app_version="1.2.3")
    schema = app.openapi()
    assert {path: set(actions) for path, actions in schema["paths"].items()} == {
        "/api/v1/connection-profiles": {"get", "post"},
        "/api/v1/connection-profiles/files": {"post"},
        "/api/v1/connection-profiles/{id}": {"put", "delete"},
        "/api/v1/connection-profiles/{id}/credential": {"get", "put", "delete"},
        "/api/v1/connection-profiles/{id}/probe": {"get", "post"},
        "/api/v1/connection-profiles/{id}/probe/{probe_id}/cancel": {"post"},
        "/api/v1/connection-profiles/{id}/catalog": {"get", "post"},
        "/api/v1/connection-profiles/{id}/catalog/{operation}/cancel": {"post"},
        "/api/v1/connection-profiles/{id}/catalog/scope": {"put"},
        "/api/v1/connection-profiles/{id}/read-check": {"get"},
        "/api/v1/connection-profiles/{id}/read-check/preview": {"post"},
        "/api/v1/connection-profiles/{id}/read-check/confirm": {"post"},
        "/api/v1/connection-profiles/{id}/read-check/jobs/{job}": {"get"},
        "/api/v1/connection-profiles/{id}/read-check/jobs/{job}/cancel": {"post"},
        "/api/v1/discovery/jobs": {"post"},
        "/api/v1/discovery/jobs/files": {"post"},
        "/api/v1/discovery/jobs/{id}": {"get"},
        "/api/v1/discovery/jobs/{id}/cancel": {"post"},
        "/health": {"get"},
        SYSTEM: {"get"},
        SETTINGS: {"get", "patch"},
    }
    with client(tmp_path) as api:
        assert api.get("/openapi.json").status_code == 404


def test_appearance_migration_and_save_preserve_existing_preferences(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path)
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "app" / "migrations")
    )
    with store.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0002_onboarding")
        connection.exec_driver_sql(
            "UPDATE app_settings SET theme = 'dark', locale = 'en', onboarding_completed = 1"
        )
    store.close()

    profile = {
        **DEFAULT_PROFILE,
        "accent": "#79C9A6",
        "opacity": 91,
        "radius": 22,
        "density": "compact",
        "motion": "cinematic",
        "speed": 120,
        "page_transitions": False,
    }
    with client(tmp_path) as api:
        assert api.get(SETTINGS).json() == {
            "theme": "dark",
            "locale": "en",
            "onboarding_completed": True,
            "appearance": DEFAULT_PROFILE,
            "startup_effects": True,
        }
        saved = api.patch(SETTINGS, json={"theme": "light", "appearance": profile})
        assert saved.status_code == 200
        expected = {
            "theme": "light",
            "locale": "en",
            "onboarding_completed": True,
            "appearance": {**profile, "accent": "#79c9a6"},
            "startup_effects": True,
        }
        assert saved.json() == expected

    with client(tmp_path) as api:
        assert api.get(SETTINGS).json() == expected
        assert (
            api.patch(SETTINGS, json={"theme": "system"}).json()["appearance"]
            == expected["appearance"]
        )
    (backup,) = tmp_path.glob("queryflow-before-migration-*.sqlite3")
    with closing(sqlite3.connect(backup)) as connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0002_onboarding",)


def test_corrupt_appearance_data_is_preserved(tmp_path: Path) -> None:
    with client(tmp_path) as api:
        assert api.get(SETTINGS).status_code == 200
    with closing(sqlite3.connect(tmp_path / "queryflow.sqlite3")) as connection:
        connection.execute("UPDATE app_settings SET appearance = 'invalid profile'")
        connection.commit()
        with client(tmp_path) as api:
            response = api.get(SETTINGS)
            assert response.status_code == 503
            assert "invalid profile" not in response.text
        assert connection.execute("SELECT appearance FROM app_settings").fetchone() == (
            "invalid profile",
        )


def test_startup_effects_migration_preserves_existing_appearance(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path)
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parents[1] / "app" / "migrations")
    )
    with store.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0003_appearance")
        connection.exec_driver_sql(
            "UPDATE app_settings SET theme = 'dark', appearance = ?",
            (
                DEFAULT_APPEARANCE.model_copy(
                    update={"accent": "#123456"}
                ).model_dump_json(),
            ),
        )
    store.close()
    with client(tmp_path) as api:
        original = api.get(SETTINGS).json()
        assert original["theme"] == "dark"
        assert original["appearance"]["accent"] == "#123456"
        assert original["startup_effects"] is True
        assert api.patch(SETTINGS, json={"startup_effects": False}).json() == {
            **original,
            "startup_effects": False,
        }
    with client(tmp_path) as api:
        assert api.get(SETTINGS).json()["startup_effects"] is False

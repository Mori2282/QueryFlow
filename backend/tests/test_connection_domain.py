import pytest
from pydantic import ValidationError

from app.connections.domain import ProfileInput, ProfileSettings

POSTGRES: dict[str, object] = {
    "kind": "postgresql",
    "name": "  Демо  ",
    "host": "DB.Example.",
    "port": 5432,
    "database": "inventory",
    "username": "reader",
    "auth": "password",
    "tls": "full",
    "timeout_seconds": 5,
}


def test_source_specific_profiles_validate_without_a_connection() -> None:
    postgres = ProfileSettings.model_validate(POSTGRES)
    assert postgres.name == "Демо"
    assert postgres.host == "db.example."
    sqlserver = ProfileSettings.model_validate(
        POSTGRES
        | {
            "kind": "sql_server",
            "auth": "integrated",
            "username": None,
            "port": None,
            "instance": "WAREHOUSE",
            "host": "[::1]",
        }
    )
    assert sqlserver.host == "::1"
    assert sqlserver.instance == "WAREHOUSE"
    sqlite = ProfileInput.model_validate(
        {
            "settings": {
                "kind": "sqlite",
                "name": "Local",
                "timeout_seconds": 2,
                "auth": "none",
                "tls": "none",
            }
        }
    )
    assert sqlite.settings.host is None


@pytest.mark.parametrize(
    "change",
    [
        {"host": "https://db.example"},
        {"host": "user@db.example"},
        {"host": "127.0.0.999"},
        {"host": "db.example:5432"},
        {"host": "fe80::1%12"},
        {"port": "5432"},
        {"port": 0},
        {"port": 65536},
        {"timeout_seconds": True},
        {"timeout_seconds": 61},
        {"tls": "none"},
        {"auth": "integrated", "username": None},
        {"username": None},
        {"name": "a\u202eb"},
        {"password": "discard-input"},
        {"kind": "sqlite"},
        {"kind": "sql_server", "tls": "ca"},
        {"kind": "sql_server", "instance": "BOTH"},
        {"kind": "sql_server", "port": None, "instance": "bad/name"},
    ],
)
def test_invalid_and_irrelevant_fields_fail(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ProfileSettings.model_validate(POSTGRES | change)


def test_credential_scope_ignores_labels_and_timeouts() -> None:
    original = ProfileSettings.model_validate(POSTGRES)
    renamed = ProfileSettings.model_validate(
        POSTGRES | {"name": "New", "timeout_seconds": 12}
    )
    changed = ProfileSettings.model_validate(POSTGRES | {"database": "another"})
    assert renamed.credential_scope() == original.credential_scope()
    assert changed.credential_scope() != original.credential_scope()


def test_webview_cannot_supply_a_path_or_a_file_for_postgres() -> None:
    with pytest.raises(ValidationError):
        ProfileInput.model_validate({"settings": POSTGRES, "file_path": "ignored"})
    with pytest.raises(ValidationError):
        ProfileInput.model_validate(
            {
                "settings": POSTGRES,
                "file_selection_id": "c1f04638-d409-4352-b542-265d79fc3363",
            }
        )

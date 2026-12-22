import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from app.catalog import (
    CatalogBusy,
    CatalogRefresh,
    CatalogState,
    CatalogStatus,
    SchemaCatalog,
)
from app.connections.credentials import CredentialInput
from app.connections.domain import ProfileInput
from app.connections.repository import ProfileRepository
from app.connections.service import ConnectionManager
from app.connectors.domain import IntrospectionResult, ProbeCode, ProbeInput
from app.connectors.metadata import ColumnOrigin
from app.main import create_app
from app.storage import SettingsStore

PREFIX = "/api/v1/connection-profiles"


def finished(client: TestClient, route: str) -> CatalogState:
    deadline = monotonic() + 8
    while monotonic() < deadline:
        response = client.get(route)
        assert response.status_code == 200
        state = CatalogState.model_validate(response.json())
        if state.status not in {CatalogStatus.RUNNING, CatalogStatus.CANCELLING}:
            return state
        sleep(0.06)
    raise AssertionError("Catalog operation did not complete")


@pytest.mark.skipif(
    sys.platform != "win32", reason="Native SQLite file selection policy"
)
def test_catalog_cache_scope_and_structure_change(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, label TEXT)")
    token = "a" * 64
    app = create_app(
        token=token, port=49152, data_dir=tmp_path / "app", app_version="0.2.3"
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:49152",
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        file = client.post(f"{PREFIX}/files", json={"path": str(source)})
        assert file.status_code == 201
        settings = {
            "kind": "sqlite",
            "name": "Fixture",
            "timeout_seconds": 6,
            "auth": "none",
            "tls": "none",
        }
        profile = client.post(
            PREFIX, json={"settings": settings, "file_selection_id": file.json()["id"]}
        )
        assert profile.status_code == 201
        route = f"{PREFIX}/{profile.json()['id']}"
        catalog = f"{route}/catalog"
        request = {"revision": 1, "schema_name": "main", "consent": True}
        assert client.get(catalog).json() is None
        assert (
            client.post(catalog, json=request | {"consent": False}).json()["code"]
            == "catalog_consent_required"
        )
        assert client.post(catalog, json=request).status_code == 202
        first = finished(client, catalog).snapshot
        assert first is not None
        assert first.profile_revision == 1 and not first.selection
        assert first.metadata.relations[0].name == "sample"
        assert str(source) not in client.get(catalog).text
        version = {
            "version": str(first.version),
            "scope_revision": str(first.scope_revision),
        }
        invalid = client.put(
            f"{catalog}/scope",
            json=version
            | {"selection": [{"relation": "sample", "columns": ["missing"]}]},
        )
        assert invalid.status_code == 422
        save = client.put(
            f"{catalog}/scope",
            json=version | {"selection": [{"relation": "sample", "columns": ["id"]}]},
        )
        assert save.status_code == 200
        saved = CatalogState.model_validate(save.json()).snapshot
        assert saved is not None and saved.selection[0].columns == ("id",)
        assert saved.scope_revision != first.scope_revision
        assert (
            client.put(f"{catalog}/scope", json=version | {"selection": []}).status_code
            == 409
        )
        assert client.post(catalog, json=request).status_code == 202
        same = finished(client, catalog).snapshot
        assert (
            same is not None
            and same.version == first.version
            and same.selection == saved.selection
        )

        with closing(sqlite3.connect(source)) as db:
            # Keep names, declared types and keys unchanged. Only the origin changes.
            with db:
                db.execute("DROP TABLE sample")
                db.execute(
                    "CREATE TABLE sample (id INTEGER PRIMARY KEY, label TEXT AS ('fixture') STORED)"
                )
        assert client.post(catalog, json=request).status_code == 202
        changed = finished(client, catalog)
        assert changed.structure_changed and changed.snapshot is not None
        assert (
            changed.snapshot.version != first.version and not changed.snapshot.selection
        )
        assert changed.snapshot.scope_revision != saved.scope_revision
        assert (
            changed.snapshot.metadata.relations[0].columns[1].origin
            is ColumnOrigin.COMPUTED
        )
        assert (
            client.put(
                f"{catalog}/scope",
                json={
                    "version": str(saved.version),
                    "scope_revision": str(saved.scope_revision),
                    "selection": [],
                },
            ).status_code
            == 409
        )
        assert (
            client.put(
                route, json={"revision": 1, "settings": settings | {"name": "Renamed"}}
            ).status_code
            == 200
        )
        assert client.get(catalog).json()["status"] == "stale"
        assert client.get(catalog).json()["snapshot"] is None
    assert b"sample" not in (tmp_path / "app/queryflow.sqlite3").read_bytes()


def test_catalog_cancel_and_credential_invalidation(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    manager = ConnectionManager(ProfileRepository(store))
    started = Event()
    ended = Event()

    def run(_: ProbeInput, _schema: str | None, cancel: Event) -> IntrospectionResult:
        started.set()
        assert cancel.wait(2)
        ended.set()
        return IntrospectionResult(
            code=ProbeCode.CANCELLED, elapsed_ms=0, metadata=None
        )

    service = SchemaCatalog(manager, run=run)
    try:
        profile = manager.create(
            ProfileInput.model_validate(
                {
                    "settings": {
                        "kind": "postgresql",
                        "name": "Fixture",
                        "timeout_seconds": 5,
                        "auth": "password",
                        "tls": "full",
                        "host": "localhost",
                        "port": 5432,
                        "database": "fixture",
                        "username": "reader",
                    }
                }
            )
        )
        value = CatalogRefresh(revision=1, schema_name="inventory", consent=True)
        assert service.refresh(profile.id, value).code is ProbeCode.PASSWORD_REQUIRED
        credential = CredentialInput.model_validate(
            {
                "revision": 1,
                "storage": "session",
                "password": "fixture-only",
            }
        )
        manager.set_credential(profile.id, credential)
        state = service.refresh(profile.id, value)
        assert started.wait(1)
        with pytest.raises(CatalogBusy):
            service.refresh(profile.id, value)
        assert (
            service.cancel(profile.id, state.operation_id).status
            is CatalogStatus.CANCELLING
        )
        assert ended.wait(1)
        stop = monotonic() + 2
        while monotonic() < stop:
            result = service.read(profile.id)
            if result and result.code is ProbeCode.CANCELLED:
                break
            sleep(0.01)
        else:
            pytest.fail("No cancellation result")
        manager.clear_credential(profile.id, 1)
        invalidated = service.read(profile.id)
        assert invalidated is not None and invalidated.status is CatalogStatus.STALE
    finally:
        service.close()
        manager.close()
        store.close()

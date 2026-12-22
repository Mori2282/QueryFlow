import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = "a" * 64
BASE = "http://127.0.0.1:49152"
PATH = "/api/v1/connection-profiles"


def api(tmp_path: Path, token: str = TOKEN) -> TestClient:
    return TestClient(
        create_app(token=TOKEN, port=49152, data_dir=tmp_path, app_version="0.2.3"),
        base_url=BASE,
        headers={"Authorization": f"Bearer {token}"},
    )


def settings() -> dict[str, object]:
    return {
        "kind": "postgresql",
        "name": "Demo",
        "host": "db.example",
        "port": 5432,
        "database": "inventory",
        "username": "reader",
        "auth": "password",
        "tls": "full",
        "timeout_seconds": 5,
    }


def test_profiles_and_credential_lifecycle_over_real_routes(tmp_path: Path) -> None:
    with api(tmp_path) as client:
        assert client.get(PATH).json() == []
        created = client.post(PATH, json={"settings": settings()})
        assert created.status_code == 201
        profile = created.json()
        assert profile["state"] == "unverified"
        assert client.get(PATH).json() == [profile]
        resource = f"{PATH}/{profile['id']}"
        credential = f"{resource}/credential"
        assert client.get(credential).json() == {"status": "missing"}
        response = client.put(
            credential,
            json={
                "revision": 1,
                "password": "synthetic-only",
                "storage": "session",
            },
        )
        assert response.status_code == 200
        assert response.json() == {"status": "session"}
        assert response.headers["X-Request-ID"]
        assert "synthetic-only" not in client.get(PATH).text
        assert b"synthetic-only" not in (tmp_path / "queryflow.sqlite3").read_bytes()
        assert client.request("DELETE", credential, json={"revision": 1}).json() == {
            "status": "missing"
        }
        updated = client.put(
            resource, json={"settings": settings() | {"name": "Renamed"}, "revision": 1}
        )
        assert updated.status_code == 200
        assert updated.json()["revision"] == 2
        assert (
            client.request("DELETE", resource, json={"revision": 1}).status_code == 409
        )
        assert client.request("DELETE", resource, json={"revision": 2}).json() == {
            "id": profile["id"]
        }
        assert client.get(credential).status_code == 404


@pytest.mark.parametrize(
    ("method", "relative"),
    [
        ("GET", ""),
        ("POST", ""),
        ("POST", "/files"),
        ("PUT", "/bad"),
        ("DELETE", "/bad"),
        ("GET", "/bad/credential"),
        ("PUT", "/bad/credential"),
        ("DELETE", "/bad/credential"),
        ("GET", "/bad/probe"),
        ("POST", "/bad/probe"),
        ("POST", "/bad/probe/bad/cancel"),
        ("GET", "/bad/catalog"),
        ("POST", "/bad/catalog"),
        ("POST", "/bad/catalog/bad/cancel"),
        ("PUT", "/bad/catalog/scope"),
    ],
)
def test_every_profile_route_requires_authorization(
    tmp_path: Path, method: str, relative: str
) -> None:
    with api(tmp_path, "wrong") as client:
        assert client.request(method, PATH + relative).status_code == 401


def test_invalid_profile_paths_and_secret_payloads_are_sanitized(
    tmp_path: Path,
) -> None:
    with api(tmp_path) as client:
        invalid = client.put(
            f"{PATH}/{uuid4()}/credential",
            json={
                "revision": 1,
                "password": "fixture-text",
                "storage": "fixture-text",
            },
        )
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "validation_error"
        assert "fixture-text" not in invalid.text
        invalid = client.post(
            PATH, json={"settings": settings(), "file_path": "fixture-text"}
        )
        assert invalid.status_code == 422
        assert "fixture-text" not in invalid.text
        invalid = client.post(f"{PATH}/files", json={"path": "fixture-text"})
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "profile_invalid_sqlite"
        assert "fixture-text" not in invalid.text


@pytest.mark.skipif(sys.platform != "win32", reason="Native SQLite file probe")
def test_authorized_probe_lifecycle_and_revision(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE sample (id INTEGER)")
    original = source.read_bytes()
    with api(tmp_path / "app") as client:
        picked = client.post(f"{PATH}/files", json={"path": str(source)})
        assert picked.status_code == 201
        configuration = {
            "kind": "sqlite",
            "name": "Fixture",
            "timeout_seconds": 5,
            "auth": "none",
            "tls": "none",
        }
        response = client.post(
            PATH,
            json={"settings": configuration, "file_selection_id": picked.json()["id"]},
        )
        resource = f"{PATH}/{response.json()['id']}"
        endpoint = f"{resource}/probe"
        assert client.get(endpoint).json() is None
        started = client.post(endpoint, json={"revision": 1})
        assert started.status_code == 202
        assert started.json()["profile_revision"] == 1
        assert client.post(f"{endpoint}/{uuid4()}/cancel").status_code == 404
        deadline = monotonic() + 6
        while monotonic() < deadline:
            response = client.get(endpoint)
            if response.json()["status"] == "finished":
                break
            sleep(0.03)
        assert response.json()["result"]["code"] == "ok"
        assert "path" not in response.text and str(source) not in response.text
        updated = client.put(
            resource,
            json={"settings": configuration | {"name": "Updated"}, "revision": 1},
        )
        assert updated.status_code == 200
        assert client.get(endpoint).json()["status"] == "stale"
        assert client.post(endpoint, json={"revision": 1}).status_code == 409
    assert source.read_bytes() == original

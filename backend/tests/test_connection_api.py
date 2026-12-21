from pathlib import Path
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

from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.discovery.domain import DiscoveryMethod, Evidence, ProviderRegistry
from app.main import create_app

ROOT = "/api/v1/discovery/jobs"
TOKEN = "a" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}
HOST = "http://127.0.0.1:53201"
REQUEST = {"consent": True, "mode": "selective", "methods": ["processes"]}


class EmptyProvider:
    method = DiscoveryMethod.PROCESSES

    def discover(self, checkpoint: Callable[[], None]) -> Iterator[Evidence]:
        checkpoint()
        return iter(())


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(
        token=TOKEN,
        port=53201,
        data_dir=tmp_path,
        app_version="0.2.2",
        discovery_registry=ProviderRegistry((EmptyProvider(),)),
    )
    with TestClient(app, base_url=HOST) as browser:
        yield browser


def test_discovery_consent_and_no_raw_request_in_errors(client: TestClient) -> None:
    assert client.post(ROOT, json=REQUEST).status_code == 401
    assert (
        client.post(ROOT, headers={**AUTH, "Origin": HOST}, json=REQUEST).status_code
        == 400
    )
    refused = client.post(ROOT, headers=AUTH, json={**REQUEST, "consent": False})
    assert refused.status_code == 403
    assert refused.json()["code"] == "discovery_consent_required"
    invalid = client.post(
        ROOT, headers=AUTH, json={**REQUEST, "path": "SYNTHETIC_SECRET"}
    )
    assert invalid.status_code == 422 and "SYNTHETIC_SECRET" not in invalid.text
    invalid_id = client.get(f"{ROOT}/SYNTHETIC_SECRET", headers=AUTH)
    assert invalid_id.status_code == 422 and "SYNTHETIC_SECRET" not in invalid_id.text


def test_start_poll_and_cancel_are_authenticated(client: TestClient) -> None:
    started = client.post(ROOT, headers=AUTH, json=REQUEST)
    assert started.status_code == 202
    job = UUID(started.json()["id"])
    path = f"{ROOT}/{job}"
    assert client.get(path).status_code == 401
    assert client.post(f"{path}/cancel").status_code == 401
    assert client.get(path, headers=AUTH).json()["found"] == 0
    assert client.post(f"{path}/cancel", headers=AUTH).status_code == 200
    assert client.get(f"{ROOT}/{uuid4()}", headers=AUTH).status_code == 404


def test_file_job_requires_private_transport_and_known_kind(client: TestClient) -> None:
    body = {"kind": "query", "path": "SYNTHETIC_SECRET"}
    assert client.post(f"{ROOT}/files", json=body).status_code == 401
    invalid = client.post(f"{ROOT}/files", headers=AUTH, json=body)
    assert invalid.status_code == 422
    assert "SYNTHETIC_SECRET" not in invalid.text

"""Production HTTP routes, synthetic trusted policy, catalog response and query worker."""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_catalog import PREFIX, finished
from test_sqlserver_admission import SID
from test_sqlserver_executor import OBSERVED, RAW, TARGET
from test_sqlserver_executor import metadata as metadata

from app.connectors.domain import IntrospectionResult, ProbeCode, ProbeInput
from app.connectors.metadata import SchemaMetadata
from app.main import create_app
from app.query_execution import windows_admission
from app.query_execution.contracts import QueryResult, VerifiedQuery


@pytest.mark.parametrize("outcome", ["value", "empty", "cancelled", "timeout", "stale"])
def test_check_route(
    tmp_path: Path,
    metadata: SchemaMetadata,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    raw: bytes | None = None
    monkeypatch.setattr(windows_admission, "read_trusted", lambda: raw)
    monkeypatch.setattr(windows_admission, "process_sid", lambda: SID)
    token = "b" * 64
    app = create_app(
        token=token, port=49152, data_dir=tmp_path / "app", app_version="0.2.3"
    )
    executor = app.state.query_executor
    executor._catalog._run = lambda *_: IntrospectionResult(
        code=ProbeCode.OK,
        elapsed_ms=1,
        metadata=metadata,
        execution_evidence=OBSERVED.inventory_sha256,
        sqlserver_binding=OBSERVED,
    )
    calls: list[VerifiedQuery] = []

    def run(
        target: ProbeInput,
        query: VerifiedQuery,
        stop: Callable[[], bool],
        expires: float,
    ) -> QueryResult:
        calls.append(query)
        if outcome == "cancelled":
            while monotonic() < expires and not stop():
                sleep(0.01)
            return QueryResult(code=ProbeCode.CANCELLED)
        if outcome == "timeout":
            return QueryResult(code=ProbeCode.TIMEOUT)
        return QueryResult(
            code=ProbeCode.OK,
            columns=("id",),
            rows=() if outcome == "empty" else ((12,),),
        )

    executor._run = run
    origin = "http://127.0.0.1:49152"
    with TestClient(
        app, base_url=origin, headers={"Authorization": f"Bearer {token}"}
    ) as client:
        source = client.post(
            PREFIX, json={"settings": TARGET.settings.model_dump(mode="json")}
        ).json()["id"]
        root = f"{PREFIX}/{source}"
        catalog = root + "/catalog"
        route = root + "/read-check"
        assert client.get(route).json()["availability"] == "unavailable"
        raw = RAW
        assert client.get(route).json()["availability"] == "refresh"
        assert (
            client.post(
                catalog, json={"revision": 1, "schema_name": "sales", "consent": True}
            ).status_code
            == 202
        )
        snapshot = finished(client, catalog).snapshot
        assert snapshot
        assert client.get(route).json()["availability"] == "select_key"
        assert (
            client.post(
                route + "/preview",
                json={"scope_revision": str(snapshot.scope_revision)},
            ).status_code
            == 409
        )
        response = client.put(
            catalog + "/scope",
            json={
                "version": str(snapshot.version),
                "scope_revision": str(snapshot.scope_revision),
                "selection": [{"relation": "items", "columns": ["id"]}],
            },
        )
        assert response.status_code == 200
        status = client.get(route)
        assert SID not in status.text and OBSERVED.inventory_sha256 not in status.text
        assert status.json()["availability"] == "ready"
        scope = {"scope_revision": status.json()["scope_revision"]}
        assert (
            client.post(
                route + "/preview", json=scope | {"sql": "SELECT 1"}
            ).status_code
            == 422
        )
        preview = client.post(route + "/preview", json=scope)
        assert preview.status_code == 200, preview.text
        info = preview.json()
        assert "TOP" in info["canonical_sql"] and info["rows"] == 1
        assert (
            sha256(info["canonical_sql"].encode()).hexdigest()
            == info["canonical_version"]
        )
        answer = {
            key: info[key]
            for key in ("validation_id", "query_version", "canonical_version")
        }
        assert (
            client.post(
                route + "/confirm", json=answer | {"consent": False}
            ).status_code
            == 409
        )
        answer["consent"] = True
        assert (
            client.post(
                route + "/confirm", json=answer | {"parameters": [1]}
            ).status_code
            == 422
        )
        assert (
            client.post(
                route + "/confirm", json=answer | {"canonical_version": "0" * 64}
            ).status_code
            == 409
        )
        assert not calls
        start = client.post(route + "/confirm", json=answer)
        assert start.status_code == 202, start.text
        job = route + "/jobs/" + start.json()["id"]
        assert client.post(route + "/confirm", json=answer).status_code == 409
        assert client.get(job.replace(source, str(uuid4()))).status_code == 409
        if outcome == "cancelled":
            assert client.post(job + "/cancel").status_code == 200
        until = monotonic() + 3
        while monotonic() < until:
            data = client.get(job).json()
            if data["outcome"] != "running":
                break
            sleep(0.01)
        assert (
            len(calls) == 1
            and calls[0].sql == info["canonical_sql"]
            and not calls[0].parameters
        )
        if outcome == "stale":
            assert data["value"] == 12
            raw = None
            data = client.get(job).json()
        assert data["outcome"] == outcome and data["value"] == (
            12 if outcome == "value" else None
        )

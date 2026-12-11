from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

HOST = "127.0.0.1:53201"
TOKEN = "a" * 64


def test_health_reports_process_liveness(tmp_path: Path) -> None:
    with TestClient(
        create_app(token=TOKEN, port=53201, data_dir=tmp_path, app_version="1.2.3"),
        base_url=f"http://{HOST}",
    ) as client:
        response = client.get("/health", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        ([], 401),
        ([("Authorization", "Bearer invalid")], 401),
        (
            [("Authorization", f"Bearer {TOKEN}"), ("Authorization", "Bearer invalid")],
            401,
        ),
        ([("Authorization", f"Bearer {TOKEN}"), ("Host", "localhost:53201")], 400),
        (
            [("Authorization", f"Bearer {TOKEN}"), ("Origin", "http://127.0.0.1:1420")],
            400,
        ),
    ],
)
def test_health_rejects_unauthorized_requests(
    headers: list[tuple[str, str]], expected_status: int, tmp_path: Path
) -> None:
    with TestClient(
        create_app(token=TOKEN, port=53201, data_dir=tmp_path, app_version="1.2.3"),
        base_url=f"http://{HOST}",
    ) as client:
        response = client.get("/health", headers=headers)

    assert response.status_code == expected_status
    assert TOKEN not in response.text

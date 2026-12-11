import json
from io import BytesIO
from pathlib import Path

import pytest

from app.sidecar import read_startup


def test_read_startup(tmp_path: Path) -> None:
    token = "a" * 64
    frame = (
        json.dumps(
            {
                "version": 2,
                "token": token,
                "data_dir": str(tmp_path),
                "app_version": "0.1.0",
            }
        ).encode()
        + b"\n"
    )
    startup = read_startup(BytesIO(frame))
    assert startup.token == token
    assert Path(startup.data_dir) == tmp_path


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        b"{}\n",
        b" " * 2048 + b"\n",
        b'{"version":1,"token":"' + b"a" * 64 + b'"}\n',
    ],
)
def test_rejects_invalid_startup(frame: bytes) -> None:
    with pytest.raises(ValueError):
        read_startup(BytesIO(frame))

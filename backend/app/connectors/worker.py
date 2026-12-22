import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from threading import Event
from time import monotonic

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.connections.domain import ProfileSettings
from app.connectors.domain import (
    ConnectorRegistry,
    Deadline,
    ProbeCode,
    ProbeInput,
    ProbeResult,
)
from app.connectors.postgres import PostgresConnector
from app.connectors.sqlite import SqliteConnector
from app.connectors.sqlserver import SqlServerConnector

WORKER_FLAG = "--queryflow-probe-worker"
MAX_INPUT = 16 * 1024
MAX_OUTPUT = 2048


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: ProfileSettings
    path: Path | None
    identity: str | None
    password: SecretStr | None
    expires: float


def worker_main() -> int:
    try:
        frame = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(frame) > MAX_INPUT:
            return 1
        payload = _Payload.model_validate_json(frame)
        target = ProbeInput(
            payload.settings, payload.path, payload.identity, payload.password
        )
        registry = ConnectorRegistry(
            (SqliteConnector(), PostgresConnector(), SqlServerConnector())
        )
        result = registry.check(target, Deadline(payload.expires, lambda: False))
        sys.stdout.buffer.write(result.model_dump_json().encode("ascii"))
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        return 1


def _command(environment: dict[str, str]) -> list[str]:
    if getattr(sys, "frozen", False):
        environment.pop("PYINSTALLER_RESET_ENVIRONMENT", None)
        return [sys.executable, WORKER_FLAG]
    root = Path(__file__).resolve().parents[2]
    environment["PYTHONPATH"] = os.pathsep.join(
        dict.fromkeys(
            (str(root), sysconfig.get_path("purelib"), sysconfig.get_path("platlib"))
        )
    )
    environment.pop("PYTHONHOME", None)
    if sys.platform == "win32":
        # A venv python.exe launcher can outlive its real child on cancellation.
        executable = str(Path(sys.base_prefix, "python.exe"))
    else:
        executable = sys.executable
    return [executable, "-s", "-m", "app.sidecar", WORKER_FLAG]


def run_probe(target: ProbeInput, cancelled: Event) -> ProbeResult:
    started = monotonic()
    expires = started + target.settings.timeout_seconds
    code = ProbeCode.INTERNAL_ERROR
    if not cancelled.is_set():
        frame = json.dumps(
            {
                "settings": target.settings.model_dump(mode="json"),
                "path": str(target.path) if target.path else None,
                "identity": target.identity,
                "password": target.password.get_secret_value()
                if target.password is not None
                else None,
                "expires": expires,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        environment = os.environ.copy()
        try:
            with subprocess.Popen(
                _command(environment),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW
                if sys.platform == "win32"
                else 0,
            ) as child:
                try:
                    pending: bytes | None = frame
                    while not cancelled.is_set() and monotonic() < expires:
                        try:
                            output, _ = child.communicate(
                                pending,
                                timeout=max(0.001, min(0.08, expires - monotonic())),
                            )
                        except subprocess.TimeoutExpired:
                            pending = None
                            continue
                        if monotonic() >= expires:
                            code = ProbeCode.TIMEOUT
                        elif child.returncode == 0 and len(output) <= MAX_OUTPUT:
                            code = ProbeResult.model_validate_json(output).code
                        break
                    else:
                        code = ProbeCode.TIMEOUT
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
        except (OSError, ValidationError):
            code = ProbeCode.INTERNAL_ERROR
    if cancelled.is_set():
        code = ProbeCode.CANCELLED
    return ProbeResult(code=code, elapsed_ms=int((monotonic() - started) * 1000))

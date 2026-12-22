import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.connections.domain import ProfileSettings
from app.connectors.domain import (
    ConnectorRegistry,
    Deadline,
    IntrospectionResult,
    ProbeCode,
    ProbeInput,
    ProbeResult,
)
from app.connectors.metadata import MAX_METADATA_BYTES, MetadataName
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
    operation: Literal["probe", "metadata"] = "probe"
    schema_name: MetadataName | None = None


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
        deadline = Deadline(payload.expires, lambda: False)
        result = (
            registry.introspect(target, payload.schema_name, deadline)
            if payload.operation == "metadata"
            else registry.check(target, deadline)
        )
        output = result.model_dump_json().encode("utf-8")
        if len(output) > MAX_METADATA_BYTES:
            return 1
        sys.stdout.buffer.write(output)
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
    code, elapsed, result = _run(
        target, cancelled, ProbeResult, MAX_OUTPUT, "probe", None
    )
    if result is None:
        return ProbeResult(code=code, elapsed_ms=elapsed)
    return result.model_copy(update={"elapsed_ms": elapsed})


def run_introspection(
    target: ProbeInput, schema: str | None, cancelled: Event
) -> IntrospectionResult:
    code, elapsed, result = _run(
        target, cancelled, IntrospectionResult, MAX_METADATA_BYTES, "metadata", schema
    )
    if result is None:
        return IntrospectionResult(code=code, elapsed_ms=elapsed, metadata=None)
    return result.model_copy(update={"elapsed_ms": elapsed})


def _run[T: ProbeResult](
    target: ProbeInput,
    cancelled: Event,
    model: type[T],
    max_output: int,
    operation: Literal["probe", "metadata"],
    schema: str | None,
) -> tuple[ProbeCode, int, T | None]:
    started = monotonic()
    expires = started + target.settings.timeout_seconds
    code = ProbeCode.INTERNAL_ERROR
    result = None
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
                "operation": operation,
                "schema_name": schema,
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
                        elif child.returncode == 0 and len(output) <= max_output:
                            result = model.model_validate_json(output)
                            code = result.code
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
        result = None
    return code, int((monotonic() - started) * 1000), result

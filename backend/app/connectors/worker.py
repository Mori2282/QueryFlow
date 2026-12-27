import json
import os
import subprocess
import sys
import sysconfig
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import BinaryIO, Literal

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.connections.domain import ConnectionKind, ProfileSettings
from app.connectors.domain import (
    ConnectorRegistry,
    Deadline,
    IntrospectionResult,
    ProbeCode,
    ProbeFailure,
    ProbeInput,
    ProbeResult,
)
from app.connectors.metadata import MAX_METADATA_BYTES, MetadataName, SchemaMetadata
from app.connectors.postgres import PostgresConnector
from app.connectors.sqlite import SqliteConnector, sqlite_evidence
from app.connectors.sqlserver import SqlServerConnector
from app.query_execution.contracts import (
    MAX_QUERY_FRAME,
    MAX_RESULT_BYTES,
    QueryCode,
    QueryFailure,
    QueryResult,
    VerifiedQuery,
)
from app.query_execution.postgres import execute_postgres
from app.query_execution.sqlite import execute_sqlite
from app.query_execution.sqlserver import execute_sqlserver

SERVER_EXECUTORS = {
    ConnectionKind.POSTGRESQL: execute_postgres,
    ConnectionKind.SQL_SERVER: execute_sqlserver,
}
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
    operation: Literal["probe", "metadata", "query"] = "probe"
    schema_name: MetadataName | None = None
    query: VerifiedQuery | None = None


def _inspect(
    target: ProbeInput,
    schema: str | None,
    deadline: Deadline,
) -> IntrospectionResult:
    evidence = None

    def capture(stream: BinaryIO) -> None:
        nonlocal evidence
        evidence = sqlite_evidence(stream, deadline)

    try:
        metadata: SchemaMetadata
        if target.settings.kind is ConnectionKind.POSTGRESQL:
            metadata, evidence = PostgresConnector().inspect(target, schema, deadline)
        elif target.settings.kind is ConnectionKind.SQL_SERVER:
            metadata, evidence = SqlServerConnector().inspect(target, schema, deadline)
        else:
            metadata = SqliteConnector().introspect(
                target, schema, deadline, capture=capture if schema == "main" else None
            )
        deadline.remaining()
        return IntrospectionResult(
            code=ProbeCode.OK,
            elapsed_ms=0,
            metadata=metadata,
            execution_evidence=evidence,
        )
    except ProbeFailure as failure:
        return IntrospectionResult(code=failure.code, elapsed_ms=0, metadata=None)


def worker_main(*, sqlserver_pin: str | None = None) -> int:
    try:
        frame = sys.stdin.buffer.readline(MAX_QUERY_FRAME + 1)
        if len(frame) > MAX_QUERY_FRAME:
            return 1
        payload = _Payload.model_validate_json(frame)
        target = ProbeInput(
            payload.settings, payload.path, payload.identity, payload.password
        )
        sqlite = SqliteConnector()
        registry = ConnectorRegistry(
            (sqlite, PostgresConnector(), SqlServerConnector())
        )
        deadline = Deadline(payload.expires, lambda: False)
        result: ProbeResult | QueryResult
        if payload.operation == "query":
            if payload.query is None:
                return 1
            try:
                # The frame cannot opt an ordinary sidecar into a DBA deployment.
                if (
                    target.settings.kind is ConnectionKind.SQL_SERVER
                    and sqlserver_pin != payload.query.evidence
                ):
                    raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
                if target.settings.kind in SERVER_EXECUTORS:
                    stopped = Event()

                    def watch_parent() -> None:
                        try:
                            os.read(0, 1)
                        finally:
                            stopped.set()

                    Thread(target=watch_parent, daemon=True).start()
                    result = SERVER_EXECUTORS[target.settings.kind](
                        target, payload.query, Deadline(payload.expires, stopped.is_set)
                    )
                elif target.settings.kind is ConnectionKind.SQLITE:
                    result = execute_sqlite(target, payload.query, deadline)
                else:
                    return 1
            except (ProbeFailure, QueryFailure) as failure:
                result = QueryResult(code=failure.code)
            except MemoryError:
                result = QueryResult(code=QueryCode.RESULT_UNSUPPORTED)
        elif len(frame) > MAX_INPUT:
            return 1
        elif payload.operation == "metadata":
            result = _inspect(target, payload.schema_name, deadline)
        else:
            result = registry.check(target, deadline)
        output = result.model_dump_json().encode("utf-8")
        if len(output) > max(MAX_METADATA_BYTES, MAX_RESULT_BYTES):
            return 1
        sys.stdout.buffer.write(
            output
            + (
                b"\n"
                if payload.operation == "query"
                and target.settings.kind in SERVER_EXECUTORS
                else b""
            )
        )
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
    code, result = _exchange(
        target, cancelled.is_set, model, max_output, expires, operation, schema
    )
    return code, int((monotonic() - started) * 1000), result


def run_query(
    target: ProbeInput,
    query: VerifiedQuery,
    interrupted: Callable[[], bool],
    expires: float,
) -> QueryResult:
    code, result = _exchange(
        target,
        interrupted,
        QueryResult,
        query.limits.result_bytes,
        expires,
        "query",
        None,
        query,
    )
    return result if result is not None else QueryResult(code=code)


def _server_exchange[T: BaseModel](
    child: subprocess.Popen[bytes],
    frame: bytes,
    model: type[T],
    max_output: int,
    interrupted: Callable[[], bool],
    expires: float,
) -> tuple[ProbeCode, T | None]:
    # Keep stdin open after the single JSON line. EOF asks the worker to
    # cancel in libpq or ODBC. Bound even an unresponsive worker in the parent.
    writer, reader = child.stdin, child.stdout
    assert writer and reader
    sent, done = Event(), Event()
    output = b""

    def exchange() -> None:
        nonlocal output
        try:
            writer.write(frame + b"\n")
            writer.flush()
            sent.set()
            output = reader.readline(max_output + 2)
        except OSError:
            pass
        finally:
            done.set()

    pump = Thread(target=exchange, daemon=True)
    pump.start()
    try:
        while not done.wait(0.04):
            if interrupted() or monotonic() >= expires:
                break
        if sent.is_set():
            writer.close()
            # A standalone one-file bootloader may still be removing its
            # extracted files after a complete response. Never publish until
            # exit, or extend cancellation grace for a blocked driver.
            if done.is_set() and output.endswith(b"\n"):
                until = min(expires, monotonic() + 3)
                while (
                    child.poll() is None and monotonic() < until and not interrupted()
                ):
                    try:
                        child.wait(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        continue
            else:
                child.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        pump.join()
    if interrupted():
        return ProbeCode.CANCELLED, None
    if monotonic() >= expires:
        return ProbeCode.TIMEOUT, None
    if child.returncode or not output.endswith(b"\n") or len(output) > max_output + 1:
        return ProbeCode.INTERNAL_ERROR, None
    return ProbeCode.OK, model.model_validate_json(output)


def _exchange[T: BaseModel](
    target: ProbeInput,
    interrupted: Callable[[], bool],
    model: type[T],
    max_output: int,
    expires: float,
    operation: Literal["probe", "metadata", "query"],
    schema: str | None,
    query: VerifiedQuery | None = None,
) -> tuple[ProbeCode, T | None]:
    code = ProbeCode.INTERNAL_ERROR
    result = None
    if not interrupted() and monotonic() < expires:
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
                "query": query.model_dump(mode="json") if query else None,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        if len(frame) > (MAX_QUERY_FRAME if query else MAX_INPUT):
            return code, None
        environment = os.environ.copy()
        environment.pop("PGPASSWORD", None)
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
                if query is not None and target.settings.kind in SERVER_EXECUTORS:
                    return _server_exchange(
                        child, frame, model, max_output, interrupted, expires
                    )
                try:
                    pending: bytes | None = frame
                    while not interrupted() and monotonic() < expires:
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
                            code = (
                                result.code
                                if isinstance(result, ProbeResult)
                                else ProbeCode.OK
                            )
                        break
                    else:
                        code = ProbeCode.TIMEOUT
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
        except (OSError, ValidationError):
            code = ProbeCode.INTERNAL_ERROR
    elif monotonic() >= expires:
        code = ProbeCode.TIMEOUT
    if interrupted():
        code = ProbeCode.CANCELLED
        result = None
    return code, result

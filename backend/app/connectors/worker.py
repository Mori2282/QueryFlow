import multiprocessing
from multiprocessing.connection import Connection
from threading import Event
from time import monotonic

from pydantic import ValidationError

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


def _check(output: Connection, target: ProbeInput, expires: float) -> None:
    with output:
        registry = ConnectorRegistry(
            (SqliteConnector(), PostgresConnector(), SqlServerConnector())
        )
        result = registry.check(target, Deadline(expires, lambda: False))
        output.send_bytes(result.model_dump_json().encode("ascii"))


def run_probe(target: ProbeInput, cancelled: Event) -> ProbeResult:
    started = monotonic()
    expires = started + target.settings.timeout_seconds
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    with reader, writer:
        worker = context.Process(target=_check, args=(writer, target, expires))
        launched = False
        code = ProbeCode.INTERNAL_ERROR
        try:
            if not cancelled.is_set():
                worker.start()
                launched = True
                writer.close()
                while not cancelled.is_set() and monotonic() < expires:
                    wait = min(0.08, max(0, expires - monotonic()))
                    if reader.poll(wait):
                        code = ProbeResult.model_validate_json(
                            reader.recv_bytes(2048)
                        ).code
                        break
                else:
                    code = ProbeCode.TIMEOUT
        except (OSError, EOFError, ValidationError):
            code = ProbeCode.INTERNAL_ERROR
        finally:
            if launched:
                worker.join(
                    0 if cancelled.is_set() or code is ProbeCode.TIMEOUT else 0.25
                )
                if worker.is_alive():
                    worker.terminate()
                    worker.join(1)
                if worker.is_alive():
                    worker.kill()
                    worker.join()
            worker.close()
    if cancelled.is_set():
        code = ProbeCode.CANCELLED
    return ProbeResult(code=code, elapsed_ms=int((monotonic() - started) * 1000))

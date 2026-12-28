"""Closed diagnostic vocabulary shared only by the two operator tools."""

from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum

from app.connectors.domain import ProbeCode, ProbeFailure
from app.query_execution.admission_contracts import AdmissionDenied


class Stage(StrEnum):
    ARGUMENTS = "arguments"
    CHALLENGE = "arguments.challenge"
    SESSION = "session.account"
    ELEVATED = "session.elevated"
    TOKEN = "session.token"
    SID = "session.sid_mismatch"
    CONNECTION = "connection"
    ENDPOINT = "connection.endpoint"
    ROLE = "connection.role"
    MODE = "connection.read_only"
    TRANSACTION = "transaction"
    METADATA = "metadata.catalog"
    INVENTORY = "metadata.inventory"
    TARGET = "metadata.target"
    READER = "metadata.effective_permissions"
    DBA = "metadata.dba"
    RECEIPT = "receipt"
    MISMATCH = "receipt.mismatch"
    EXPIRED = "receipt.expired"
    CHANGED = "receipt.inventory_changed"
    ACL = "publication.access"
    WRITE = "publication.unexpected_write_access"
    READ = "publication.trusted_read"
    FORMAT = "publication.format"
    STATE = "publication.state"
    VALIDITY = "publication.validity"
    JOURNAL = "publication.journal"
    PUBLISH = "publication.write_or_readback"


class Diagnostic(AdmissionDenied):
    def __init__(self, step: Stage, code: ProbeCode | None = None) -> None:
        super().__init__()
        self.step = step
        self.code = code


def safe_code(error: Exception) -> str:
    # Never include arguments, ODBC text, SQL, Windows names, paths or model input.
    if not isinstance(error, Diagnostic) or type(error.step) is not Stage:
        return "internal"
    suffix = "." + error.code.value if type(error.code) is ProbeCode else ""
    return error.step.value + suffix


@contextmanager
def stage(step: Stage) -> Iterator[None]:
    try:
        yield
    except Diagnostic:
        raise
    except ProbeFailure as error:
        raise Diagnostic(step, error.code) from None
    except Exception:
        raise Diagnostic(step) from None

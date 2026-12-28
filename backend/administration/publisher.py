"""Run from a trusted administrator checkout, never from the application."""

import argparse
import getpass
import json
import os
import secrets
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import BinaryIO
from uuid import uuid4

from administration import registry
from administration.diagnostics import Diagnostic, Stage, safe_code, stage
from administration.inspection import QA, inspect, receipt
from app.query_execution.admission_contracts import (
    ActiveAdmission,
    AdmissionDenied,
    InventoryBinding,
    check_successor,
    parse_document,
    validity_end,
)
from app.query_execution.windows_admission import read_policy

if sys.platform == "win32":
    import msvcrt


class InputCancelled(Exception):
    """Interrupted before opening the journal or writing any registry value."""


def _utc(instant: datetime) -> str:
    if instant.tzinfo is not UTC or instant.microsecond:
        raise AdmissionDenied
    return instant.isoformat().replace("+00:00", "Z")


def issue(
    binding: InventoryBinding, previous: bytes | None, now: datetime, hours: int = 24
) -> bytes:
    if type(hours) is not int or not 1 <= hours <= 168:
        raise AdmissionDenied
    number = 1 if previous is None else parse_document(previous).generation + 1
    fields = binding.model_dump(mode="json")
    fields.update(
        formatVersion=1,
        policyVersion=1,
        publicationId=str(uuid4()),
        generation=number,
        state="active",
        issuedAt=_utc(now),
        notBefore=_utc(now),
        expiresAt=_utc(validity_end(now, timedelta(hours=hours))),
    )
    raw = json.dumps(fields, separators=(",", ":")).encode()
    parse_document(raw)
    if previous is not None:
        check_successor(previous, raw)
    return raw


def revoke(previous: bytes, now: datetime) -> bytes:
    old = parse_document(previous)
    raw = json.dumps(
        dict(
            formatVersion=1,
            policyVersion=1,
            publicationId=str(old.publication_id),
            generation=old.generation + 1,
            state="revoked",
            revokedAt=_utc(now),
        ),
        separators=(",", ":"),
    ).encode()
    check_successor(previous, raw)
    return raw


def _record(raw: bytes) -> dict[str, object]:
    doc = parse_document(raw)
    event = doc.issued_at if isinstance(doc, ActiveAdmission) else doc.revoked_at
    return dict(
        generation=doc.generation,
        state=doc.state,
        publication=str(doc.publication_id),
        time=_utc(event),
        documentSha256=sha256(raw).hexdigest(),
        operator=getpass.getuser(),
    )


def check_log(log: BinaryIO, previous: bytes | None) -> None:
    log.seek(0)
    latest = None
    for number, line in enumerate(log, 1):
        row = json.loads(line)
        if not line.endswith(b"\n") or row["generation"] != number:
            raise AdmissionDenied
        latest = row
    if latest != (None if previous is None else _record(previous)):
        raise AdmissionDenied


@contextmanager
def journal(install: bool) -> Iterator[BinaryIO]:
    # One trusted administrator account, independent of the registry image.
    path = Path.home() / "QueryFlow-DBA-v1.jsonl"
    if path.is_symlink() or path.is_junction():
        raise AdmissionDenied
    with path.open("x+b" if install else "r+b", buffering=0) as log:
        msvcrt.locking(log.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield log
        finally:
            log.seek(0)
            msvcrt.locking(log.fileno(), msvcrt.LK_UNLCK, 1)


def publish(log: BinaryIO, sid: str, previous: bytes | None, raw: bytes) -> None:
    check_log(log, previous)
    doc = parse_document(raw)
    if previous is not None:
        check_successor(previous, raw)
    if doc.generation != (
        1 if previous is None else parse_document(previous).generation + 1
    ):
        raise AdmissionDenied
    if isinstance(doc, ActiveAdmission):
        if doc.reader_sid != sid:
            raise AdmissionDenied
    elif previous is None:
        raise AdmissionDenied
    # Reserve the generation durably before replacing the one value. If an
    # interruption leaves a mismatch, require manual reconciliation, never replay.
    line = json.dumps(_record(raw), separators=(",", ":")).encode() + b"\n"
    if log.write(line) != len(line):
        raise AdmissionDenied
    log.flush()
    os.fsync(log.fileno())
    print("Generation reserved. Writing and verifying machine policy.", flush=True)
    registry.replace(sid, previous, raw)


def approved(install: bool) -> tuple[InventoryBinding, bytes | None]:
    first = inspect(QA, admin=True)
    with stage(Stage.READ):
        previous = None if install else read_policy(first.reader_sid)
    challenge = secrets.token_hex(8)
    start = monotonic()
    until = datetime.now().astimezone() + timedelta(minutes=15)
    print(
        f"Complete both checks before {until:%H:%M:%S %z} (15 min). Reader: inspect",
        challenge,
        flush=True,
    )
    try:
        answer = input("Verified reader receipt (64 hex): ").strip()
    except (KeyboardInterrupt, EOFError):
        raise InputCancelled from None
    if monotonic() - start >= 900:
        raise Diagnostic(Stage.EXPIRED)
    if not answer.isascii() or not secrets.compare_digest(
        answer, receipt(first, challenge)
    ):
        raise Diagnostic(Stage.MISMATCH)
    if inspect(QA, admin=True) != first:
        raise Diagnostic(Stage.CHANGED)
    if monotonic() - start >= 900:
        raise Diagnostic(Stage.EXPIRED)
    return first, previous


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Publish only the dedicated local reporting fixture"
    )
    parser.add_argument("action", choices=("install", "renew", "revoke"))
    parser.add_argument(
        "--hours", type=int, choices=range(1, 169), metavar="1..168", default=24
    )
    args = parser.parse_args()
    with stage(Stage.SESSION):
        registry.require_elevated()
    install = args.action == "install"
    if install:
        with stage(Stage.STATE):
            registry.require_empty()
        with stage(Stage.JOURNAL):
            if (Path.home() / "QueryFlow-DBA-v1.jsonl").exists():
                raise AdmissionDenied
    previous: bytes | None
    if args.action == "revoke":
        with stage(Stage.STATE):
            previous = registry.current()
            old = parse_document(previous)
            if not isinstance(old, ActiveAdmission):
                raise AdmissionDenied
            sid = old.reader_sid
            raw = revoke(previous, datetime.now(UTC).replace(microsecond=0))
    else:
        observed, previous = approved(install)
        sid = observed.reader_sid
        raw = issue(
            observed, previous, datetime.now(UTC).replace(microsecond=0), args.hours
        )
    with stage(Stage.JOURNAL), journal(install) as log:
        with stage(Stage.PUBLISH):
            publish(log, sid, previous, raw)
    doc = parse_document(raw)
    print("PASS read-back:", doc.state, "generation", doc.generation)


def cli() -> None:
    try:
        main()
    except InputCancelled:
        sys.exit(
            "CANCELLED receipt input. No journal or registry writes. Discard challenge."
        )
    except KeyboardInterrupt:
        sys.exit(
            "STOP interrupted. Check journal and machine policy before proceeding."
        )
    except Exception as error:
        sys.exit(f"STOP {safe_code(error)}. Check state and journal before proceeding.")


if __name__ == "__main__":
    cli()

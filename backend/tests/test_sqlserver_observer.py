"""Negative controls for QA evidence. No database or Windows account is used."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows QA observer")


@pytest.mark.parametrize(
    "failure", ["lost", "replaced", "orphan", "never_started", "short", "none"]
)
def test_observer_requires_matching_activity_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    import sqlserver_observer as obs
    from sqlserver_reader_qa import CheckFailed

    clock = 0.0
    count = 0

    def advance(duration: float) -> None:
        nonlocal clock
        clock += duration

    class Samples:
        def execute(self, sql: str, *args: object) -> "Samples":
            if sql == obs.ACTIVE:
                assert args == (b"digest",)
            else:
                assert sql == obs.GONE and args == (40, "connection", 17, 17)
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            nonlocal count
            count += 1
            if failure == "never_started" or (failure == "lost" and count > 1):
                return []
            tx = 44 if failure == "replaced" and count > 1 else 17
            return [(40, "connection", tx, count)]

        def fetchval(self) -> int:
            return int(failure != "orphan")

    monkeypatch.setattr(obs, "monotonic", lambda: clock)
    monkeypatch.setattr(obs, "sleep", advance)
    cancel = failure != "short"
    for label in ("cancel.requested", "cancelled.client", "timeout.client"):
        (tmp_path / label).touch()
    if failure == "none":
        obs.observe(Samples(), tmp_path, b"digest", cancel)
        assert (tmp_path / "cancelled.gone").exists()
    else:
        with pytest.raises((CheckFailed, RuntimeError)):
            obs.observe(Samples(), tmp_path, b"digest", cancel)
        assert not list(tmp_path.glob("*.gone"))


@pytest.mark.parametrize("change", ["hash", "client_only", "error", "none"])
def test_report_must_include_both_stale_confirmations(
    tmp_path: Path, change: str
) -> None:
    import sqlserver_observer as obs
    from sqlserver_reader_qa import CheckFailed

    checks = [
        "reader_inventory",
        "computed_denied",
        "confirmed_rows",
        "row_bound",
        "byte_bound",
        "cancelled",
        "timeout",
        "reopen",
        "permission_stale",
        "permission_restored",
        "physical_stale",
    ]
    record = {
        "passed": checks[:8] if change == "client_only" else checks,
        "error": "failed" if change == "error" else None,
        "worker_sha256": "b" * 64 if change == "hash" else "a" * 64,
    }
    (tmp_path / "reader-result.json").write_text(json.dumps(record), encoding="ascii")
    if change == "none":
        obs.verify_client(tmp_path, "a" * 64)
    else:
        with pytest.raises(CheckFailed):
            obs.verify_client(tmp_path, "a" * 64)

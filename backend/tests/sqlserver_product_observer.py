"""Read-only operator observation. No maintenance, impersonation or policy writes."""

import ctypes
import json
import os
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

import pyodbc  # type: ignore[import-not-found]

if TYPE_CHECKING or not __package__:
    from sqlserver_observer import ACTIVE, READER, ROOT, baseline, observe, session
    from sqlserver_vectors import check, signal, wait_signal
else:
    from tests.sqlserver_observer import (
        ACTIVE,
        READER,
        ROOT,
        baseline,
        observe,
        session,
    )
    from tests.sqlserver_vectors import check, signal, wait_signal

EXPECTED = [
    "reader_inventory",
    "computed_denied",
    "confirmed_rows",
    "two_slots",
    "replay_denied",
    "row_bound",
    "byte_bound",
    "cancelled",
    "timeout",
    "reopen",
]


def main() -> None:
    check(not ctypes.windll.shell32.IsUserAnAdmin(), "use the regular DBA desktop")
    pyodbc.pooling = False
    sha = sha256(
        (ROOT / "dist/windows/release/queryflow-backend.exe").read_bytes()
    ).hexdigest()
    directory = Path(os.environ["PUBLIC"]) / "Documents" / ("QueryFlow-354E-" + sha[:8])
    check(
        directory.is_dir()
        and not directory.is_symlink()
        and not directory.is_junction(),
        "staging",
    )
    check(
        not any(
            p.name.endswith(
                (".ready", ".active", ".client", ".requested", ".gone", ".json")
            )
            for p in directory.iterdir()
        ),
        "prior run",
    )
    with session() as db:
        initial = baseline(db)
        db.execute(ACTIVE, initial[1]).fetchall()

        def idle() -> bool:
            return bool(
                db.execute(
                    f"SELECT COUNT(*) FROM sys.dm_exec_sessions WHERE original_security_id=({READER})"
                ).fetchval()
                == 0
            )

        check(idle(), "close all reader clients")
        signal(directory, "dba.ready")
        print(
            "DBA READY (10 min). Start the external controller in the reader session.",
            flush=True,
        )
        cancel = observe(db, directory, initial[1], True)
        timeout = observe(db, directory, initial[1], False)
        wait_signal(directory, "reader.done", 30)
        client = directory / "reader-result.json"
        check(client.is_file() and not client.is_symlink(), "client report")
        with client.open("rb") as stream:
            raw = stream.read(1025)
        check(
            len(raw) <= 1024
            and json.loads(raw) == {"worker_sha256": sha, "passed": EXPECTED},
            "client report mismatch",
        )
        check(idle() and baseline(db) == initial, "sessions or metadata changed")
    result = {
        "worker_sha256": sha,
        "cancel": cancel,
        "timeout": timeout,
        "read_only": True,
        "idle": True,
    }
    with (ROOT / "dist" / ("observer-354E-" + sha[:8] + ".json")).open(
        "x", encoding="ascii"
    ) as output:
        json.dump(result, output)
    print(
        "DBA PASS. Both observed and gone. READ_ONLY. No reader sessions.",
        cancel,
        timeout,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("STOP", type(exc).__name__)
        raise SystemExit(1) from None

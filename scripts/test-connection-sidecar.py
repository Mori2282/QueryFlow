import argparse
import http.client
import json
import os
import secrets
import socket
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def sidecar(data_dir):
    executable = ROOT / "dist/windows/release/queryflow-backend.exe"
    token = secrets.token_hex(32)
    with subprocess.Popen(
        [executable],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"},
    ) as process:
        assert process.stdin is not None and process.stdout is not None
        frames: Queue[bytes] = Queue(maxsize=1)
        read_frame = process.stdout.readline
        Thread(target=lambda: frames.put(read_frame(4096)), daemon=True).start()
        try:
            process.stdin.write(
                json.dumps(
                    {
                        "version": 2,
                        "token": token,
                        "data_dir": str(data_dir),
                        "app_version": "0.2.3",
                    }
                ).encode("utf-8")
                + b"\n"
            )
            process.stdin.flush()
            try:
                frame = frames.get(timeout=15)
            except Empty:
                raise AssertionError(
                    "Packaged sidecar did not send its startup frame"
                ) from None
            assert frame.endswith(b"\n"), "Invalid startup frame from packaged sidecar"
            port = json.loads(frame)["port"]

            def request(method, path, body=None, expected=200):
                with closing(
                    http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                ) as connection:
                    connection.request(
                        method,
                        path,
                        json.dumps(body) if body is not None else None,
                        {
                            "Authorization": f"Bearer {token}",
                            "Content-Type": "application/json",
                        },
                    )
                    reply = connection.getresponse()
                    result = json.loads(reply.read())
                    assert reply.status == expected, (
                        method,
                        reply.status,
                        result.get("code") if isinstance(result, dict) else None,
                    )
                    return result

            deadline = monotonic() + 10
            while True:
                try:
                    assert request("GET", "/health") == {"status": "ok"}
                    break
                except (ConnectionError, TimeoutError):
                    if monotonic() >= deadline:
                        raise
                    sleep(0.06)
            yield request
        finally:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            assert process.returncode == 0


def result(request, path, revision=1):
    ticket = request("POST", f"{path}/probe", {"revision": revision}, expected=202)
    limit = monotonic() + 20
    while monotonic() < limit:
        snapshot = request("GET", f"{path}/probe")
        assert snapshot["id"] == ticket["id"]
        if snapshot["status"] == "finished":
            return snapshot["result"]["code"]
        sleep(0.06)
    raise AssertionError("Probe did not complete")


def check_odbc_failure(request, base, *, expect_driver):
    with socket.socket() as reserved_port:
        reserved_port.bind(("127.0.0.1", 0))
        profile = request(
            "POST",
            base,
            {
                "settings": {
                    "kind": "sql_server",
                    "name": "Fixture",
                    "timeout_seconds": 6,
                    "auth": "integrated",
                    "tls": "full",
                    "host": "127.0.0.1",
                    "port": reserved_port.getsockname()[1],
                    "database": "qf_fixture",
                }
            },
            expected=201,
        )
        code = result(request, f"{base}/{profile['id']}")
    expected = {"timeout", "server_unavailable"}
    if not expect_driver:
        expected.add("driver_missing")
    assert code in expected, code
    print(f"Packaged SQL Server result for unavailable loopback endpoint: {code}.")


def start_blocked_probe(request, base, listener):
    profile = request(
        "POST",
        base,
        {
            "settings": {
                "kind": "postgresql",
                "name": "Shutdown fixture",
                "timeout_seconds": 30,
                "auth": "password",
                "tls": "full",
                "host": "127.0.0.1",
                "port": listener.getsockname()[1],
                "database": "qf_fixture",
                "username": "qf_reader",
            }
        },
        expected=201,
    )
    path = f"{base}/{profile['id']}"
    request(
        "PUT",
        f"{path}/credential",
        {
            "password": "fixture-reader",
            "storage": "session",
            "revision": 1,
        },
    )
    request("POST", f"{path}/probe", {"revision": 1}, expected=202)
    client, _ = listener.accept()
    return client


def main():
    parser = argparse.ArgumentParser(
        description="Exercise the packaged QueryFlow connector process"
    )
    parser.add_argument("--postgres-port", type=int)
    parser.add_argument("--expect-odbc18", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="queryflow-probe-", dir=ROOT / "dist") as temporary:
        folder = Path(temporary)
        source = folder / "fixture.sqlite"
        with closing(sqlite3.connect(source)) as db:
            db.execute("CREATE TABLE sample (id INTEGER)")
        before = source.read_bytes()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(10)
            with sidecar(folder / "app") as request:
                check_connectors(request, args, folder, source, before)
                blocked = start_blocked_probe(
                    request, "/api/v1/connection-profiles", listener
                )
            with blocked:
                blocked.settimeout(3)
                try:
                    while blocked.recv(4096):
                        pass
                except ConnectionResetError:
                    pass
            print(
                "Packaged sidecar closed normally and released an active probe socket."
            )


def check_connectors(request, args, folder, source, before):
    base = "/api/v1/connection-profiles"
    picked = request("POST", f"{base}/files", {"path": str(source)}, expected=201)
    sqlite = request(
        "POST",
        base,
        {
            "settings": {
                "kind": "sqlite",
                "name": "Fixture",
                "timeout_seconds": 6,
                "auth": "none",
                "tls": "none",
            },
            "file_selection_id": picked["id"],
        },
        expected=201,
    )
    code = result(request, f"{base}/{sqlite['id']}")
    assert code == "ok", code
    assert source.read_bytes() == before
    print("Packaged SQLite probe passed with unchanged source bytes.")
    if args.postgres_port:
        profile = request(
            "POST",
            base,
            {
                "settings": {
                    "kind": "postgresql",
                    "name": "Fixture",
                    "timeout_seconds": 6,
                    "auth": "password",
                    "tls": "full",
                    "host": "localhost",
                    "port": args.postgres_port,
                    "database": "qf_fixture",
                    "username": "qf_reader",
                }
            },
            expected=201,
        )
        path = f"{base}/{profile['id']}"
        request(
            "PUT",
            f"{path}/credential",
            {"password": "fixture-reader", "storage": "session", "revision": 1},
        )
        code = result(request, path)
        assert code == "ok", code
        assert b"fixture-reader" not in (folder / "app/queryflow.sqlite3").read_bytes()
        print("Packaged PostgreSQL probe passed over verified TLS.")
    check_odbc_failure(request, base, expect_driver=args.expect_odbc18)


if __name__ == "__main__":
    main()

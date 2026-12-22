import socket
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from threading import Event, Timer
from time import monotonic, sleep

import pytest
from pydantic import SecretStr

from app.connections.credentials import CredentialInput, CredentialStorage
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileInput,
    ProfileSettings,
    ProfileUpdate,
    TlsVerification,
)
from app.connections.repository import ProfileRepository
from app.connections.service import ConnectionManager, verify_sqlite
from app.connectors.domain import ProbeCode, ProbeInput, ProbeResult
from app.connectors.jobs import ProbeBusy, ProbeJobs, ProbeStatus
from app.connectors.worker import run_probe
from app.storage import SettingsStore


def postgres(port: int = 5432, timeout: int = 5) -> ProfileSettings:
    return ProfileSettings(
        kind=ConnectionKind.POSTGRESQL,
        name="Fixture",
        timeout_seconds=timeout,
        auth=Authentication.PASSWORD,
        tls=TlsVerification.FULL,
        host="127.0.0.1",
        port=port,
        database="inventory",
        username="reader",
    )


def install_session(
    manager: ConnectionManager, profile_id: object, revision: int
) -> None:
    from uuid import UUID

    assert isinstance(profile_id, UUID)
    manager.set_credential(
        profile_id,
        CredentialInput(
            revision=revision,
            password=SecretStr("fixture"),
            storage=CredentialStorage.SESSION,
        ),
    )


def test_job_rejects_parallel_and_cancels_stale_on_edit(tmp_path: Path) -> None:
    entered, exited = Event(), Event()

    def fake_run(target: ProbeInput, cancelled: Event) -> ProbeResult:
        assert target.password == SecretStr("fixture")
        entered.set()
        if cancelled.wait(2):
            exited.set()
        return ProbeResult(code=ProbeCode.OK, elapsed_ms=1)

    store = SettingsStore(tmp_path)
    store.migrate()
    manager = ConnectionManager(ProfileRepository(store))
    jobs = ProbeJobs(manager, fake_run)
    try:
        profile = manager.create(ProfileInput(settings=postgres()))
        install_session(manager, profile.id, 1)
        previous = jobs.start(profile.id, 1)
        assert entered.wait(1)
        assert previous.status is ProbeStatus.RUNNING
        with pytest.raises(ProbeBusy):
            jobs.start(profile.id, 1)
        manager.update(
            profile.id,
            ProfileUpdate(
                revision=1, settings=postgres().model_copy(update={"name": "Changed"})
            ),
        )
        stale = jobs.current(profile.id)
        assert stale and stale.status is ProbeStatus.STALE and stale.result is None
        assert exited.wait(1)
    finally:
        jobs.close()
        manager.close()
        store.close()


def test_completed_result_stales_on_password_change_and_can_retry(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path)
    store.migrate()
    manager = ConnectionManager(ProfileRepository(store))
    jobs = ProbeJobs(
        manager, lambda target, cancelled: ProbeResult(code=ProbeCode.OK, elapsed_ms=1)
    )
    try:
        profile = manager.create(ProfileInput(settings=postgres()))
        install_session(manager, profile.id, 1)
        first = jobs.start(profile.id, 1)
        deadline = monotonic() + 2
        while monotonic() < deadline:
            snapshot = jobs.current(profile.id)
            if snapshot and snapshot.result:
                break
            sleep(0.01)
        assert snapshot and snapshot.result and snapshot.result.code is ProbeCode.OK
        install_session(manager, profile.id, 1)
        stale = jobs.current(profile.id)
        assert stale and stale.status is ProbeStatus.STALE and stale.result is None
        assert jobs.start(profile.id, 1).id != first.id
    finally:
        jobs.close()
        manager.close()
        store.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows probe worker")
def test_process_probe_closes_and_preserves_a_real_sqlite_file(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE sample (id INTEGER)")
    path, identity = verify_sqlite(source)
    original = path.read_bytes()
    settings = ProfileSettings(
        kind=ConnectionKind.SQLITE,
        name="Fixture",
        timeout_seconds=5,
        auth=Authentication.NONE,
        tls=TlsVerification.NONE,
    )
    assert run_probe(ProbeInput(settings, path, identity), Event()).code is ProbeCode.OK
    assert path.read_bytes() == original
    source.rename(tmp_path / "released.sqlite")


def test_process_enforces_timeout_and_cancellation_against_unresponsive_loopback() -> (
    None
):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        result = run_probe(
            ProbeInput(postgres(port, 1), password=SecretStr("fixture")), Event()
        )
        assert result.code is ProbeCode.TIMEOUT and result.elapsed_ms < 3500
        cancelled = Event()
        timer = Timer(0.2, cancelled.set)
        timer.start()
        try:
            result = run_probe(
                ProbeInput(postgres(port), password=SecretStr("fixture")), cancelled
            )
            assert result.code is ProbeCode.CANCELLED and result.elapsed_ms < 3500
        finally:
            timer.cancel()
            timer.join()

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event, RLock, Thread
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from app.connections.domain import Authentication
from app.connections.repository import MAX_PROFILES, ProfileNotFound
from app.connections.service import ConnectionManager, ProbeVersion
from app.connectors.domain import ProbeCode, ProbeInput, ProbeResult
from app.connectors.worker import run_probe


class ProbeBusy(Exception):
    pass


class ProbeNotFound(Exception):
    pass


class ProbeStatus(StrEnum):
    RUNNING = "running"
    CANCELLING = "cancelling"
    FINISHED = "finished"
    STALE = "stale"


class ProbeSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    profile_revision: int
    status: ProbeStatus
    result: ProbeResult | None


@dataclass
class _Job:
    id: UUID
    version: ProbeVersion
    cancelled: Event = field(default_factory=Event)
    result: ProbeResult | None = None


class ProbeJobs:
    def __init__(
        self,
        profiles: ConnectionManager,
        run: Callable[[ProbeInput, Event], ProbeResult] = run_probe,
    ) -> None:
        self._profiles = profiles
        self._run = run
        self._lock = RLock()
        self._jobs: dict[UUID, _Job] = {}
        self._thread: Thread | None = None
        self._active: _Job | None = None
        self._closed = False

    def start(self, profile_id: UUID, revision: int) -> ProbeSnapshot:
        with self._lock:
            if self._closed or self._active is not None:
                raise ProbeBusy
            access = self._profiles.prepare_probe(profile_id, revision)
            job = _Job(uuid4(), access.version)
            self._jobs.pop(profile_id, None)
            if len(self._jobs) >= MAX_PROFILES:
                del self._jobs[next(iter(self._jobs))]
            self._jobs[profile_id] = job
            if access.credential_unavailable:
                job.result = ProbeResult(
                    code=ProbeCode.CREDENTIAL_STORE_UNAVAILABLE, elapsed_ms=0
                )
            elif (
                access.record.profile.settings.auth is Authentication.PASSWORD
                and access.password is None
            ):
                job.result = ProbeResult(code=ProbeCode.PASSWORD_REQUIRED, elapsed_ms=0)
            else:
                record = access.record
                target = ProbeInput(
                    record.profile.settings,
                    record.path,
                    record.identity,
                    access.password,
                )
                self._active = job
                self._thread = Thread(
                    target=self._complete, args=(job, target), daemon=True
                )
                try:
                    self._thread.start()
                except RuntimeError:
                    self._active = None
                    self._thread = None
                    job.result = ProbeResult(
                        code=ProbeCode.INTERNAL_ERROR, elapsed_ms=0
                    )
            return self._snapshot(job, access.version)

    def _complete(self, job: _Job, target: ProbeInput) -> None:
        try:
            result = self._run(target, job.cancelled)
        except Exception:
            result = ProbeResult(code=ProbeCode.INTERNAL_ERROR, elapsed_ms=0)
        with self._lock:
            if job.cancelled.is_set():
                result = ProbeResult(
                    code=ProbeCode.CANCELLED, elapsed_ms=result.elapsed_ms
                )
            job.result = result
            self._active = None

    def _snapshot(self, job: _Job, version: ProbeVersion) -> ProbeSnapshot:
        if job.version != version:
            job.cancelled.set()
            status, result = ProbeStatus.STALE, None
        elif job.result is not None:
            status, result = ProbeStatus.FINISHED, job.result
        else:
            status, result = (
                (
                    ProbeStatus.CANCELLING
                    if job.cancelled.is_set()
                    else ProbeStatus.RUNNING
                ),
                None,
            )
        return ProbeSnapshot(
            id=job.id, profile_revision=job.version[0], status=status, result=result
        )

    def current(self, profile_id: UUID) -> ProbeSnapshot | None:
        with self._lock:
            job = self._jobs.get(profile_id)
            try:
                version = self._profiles.probe_version(profile_id)
            except ProfileNotFound:
                if job:
                    job.cancelled.set()
                    self._jobs.pop(profile_id, None)
                raise
            return self._snapshot(job, version) if job else None

    def cancel(self, profile_id: UUID, id: UUID) -> ProbeSnapshot:
        with self._lock:
            job = self._jobs.get(profile_id)
            if job is None or job.id != id:
                raise ProbeNotFound
            if job.result is None:
                job.cancelled.set()
            return self._snapshot(job, self._profiles.probe_version(profile_id))

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._active:
                self._active.cancelled.set()
            thread = self._thread
        if thread:
            thread.join(3)

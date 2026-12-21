import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from threading import Event, Lock
from time import monotonic
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict

from app.discovery.aggregate import aggregate
from app.discovery.domain import (
    DiscoveryMethod,
    DiscoveryProvider,
    DiscoveryResult,
    Evidence,
    ProviderLimit,
    ProviderRegistry,
    ProviderUnavailable,
)
from app.discovery.selection import DiscoverySelection, selected_methods

MAX_JOBS = 8
MAX_RESULTS = 64
MAX_EVIDENCE_PER_METHOD = 256
WORKERS = 2


class JobStatus(StrEnum):
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MethodStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    LIMITED = "limited"


class MethodProgress(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    method: DiscoveryMethod
    status: MethodStatus
    elapsed_ms: int
    observations: int


class DiscoverySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    status: JobStatus
    started_at: AwareDatetime
    elapsed_ms: int
    methods: tuple[MethodProgress, ...]
    sources: tuple[DiscoveryResult, ...]
    found: int
    duplicates: int
    evidence_count: int
    unavailable_methods: int
    failed_methods: int
    limited: bool


class JobBusy(Exception):
    pass


class JobNotFound(Exception):
    pass


class ProviderInterrupted(Exception):
    pass


@dataclass
class MethodRun:
    method: DiscoveryMethod
    status: MethodStatus = MethodStatus.PENDING
    elapsed_ms: int = 0


@dataclass
class Job:
    id: UUID
    started_at: datetime
    started: float
    methods: list[MethodRun]
    status: JobStatus = JobStatus.RUNNING
    ended: float | None = None
    stop: Event = field(default_factory=Event)
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    evidence: list[Evidence] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock)


def collect(
    job: Job, provider: DiscoveryProvider, stop: Event, deadline: float
) -> MethodStatus:
    def checkpoint() -> None:
        if job.stop.is_set() or stop.is_set() or monotonic() >= deadline:
            raise ProviderInterrupted

    try:
        for index, observed in enumerate(provider.discover(checkpoint)):
            checkpoint()
            if index >= MAX_EVIDENCE_PER_METHOD:
                return MethodStatus.LIMITED
            if observed.method != provider.method:
                return MethodStatus.FAILED
            with job.lock:
                checkpoint()
                job.evidence.append(observed)
        checkpoint()
        return MethodStatus.COMPLETED
    except ProviderInterrupted:
        return MethodStatus.CANCELLED if job.stop.is_set() else MethodStatus.TIMED_OUT
    except ProviderLimit:
        return MethodStatus.LIMITED
    except (PermissionError, ProviderUnavailable):
        return MethodStatus.UNAVAILABLE
    except Exception:
        return MethodStatus.FAILED


class DiscoveryJobs:
    """One desktop task at a time, with separately bounded native work."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        method_timeout: float = 2.5,
        job_timeout: float = 12.0,
    ) -> None:
        self.registry = registry
        self.method_timeout = method_timeout
        self.job_timeout = job_timeout
        self._jobs: dict[UUID, Job] = {}
        self._task: asyncio.Task[None] | None = None
        self._pool = ThreadPoolExecutor(
            max_workers=WORKERS, thread_name_prefix="discovery"
        )
        self._workers: set[asyncio.Future[MethodStatus]] = set()
        self._closed = False

    def start(self, selection: DiscoverySelection) -> DiscoverySnapshot:
        return self._start(selected_methods(selection))

    def start_files(self, provider: DiscoveryProvider) -> DiscoverySnapshot:
        return self._start((DiscoveryMethod.FILES,), scoped=provider)

    def _start(
        self,
        methods: tuple[DiscoveryMethod, ...],
        *,
        scoped: DiscoveryProvider | None = None,
    ) -> DiscoverySnapshot:
        if self._closed or (self._task is not None and not self._task.done()):
            raise JobBusy
        if len(self._jobs) == MAX_JOBS:
            del self._jobs[next(iter(self._jobs))]
        job = Job(
            uuid4(),
            datetime.now(UTC),
            monotonic(),
            [MethodRun(method) for method in methods],
        )
        self._jobs[job.id] = job
        self._task = asyncio.create_task(self._run(job, scoped))
        return self.snapshot(job.id)

    def snapshot(self, job_id: UUID) -> DiscoverySnapshot:
        job = self._find(job_id)
        with job.lock:
            evidence = list(job.evidence)
        results, duplicates, count = aggregate(evidence, job.id, job.started_at)
        states = [method.status for method in job.methods]
        return DiscoverySnapshot(
            id=job.id,
            status=job.status,
            started_at=job.started_at,
            elapsed_ms=round(((job.ended or monotonic()) - job.started) * 1000),
            methods=tuple(
                MethodProgress(
                    method=run.method,
                    status=run.status,
                    elapsed_ms=run.elapsed_ms,
                    observations=sum(item.method == run.method for item in evidence),
                )
                for run in job.methods
            ),
            sources=tuple(results[:MAX_RESULTS]),
            found=len(results),
            duplicates=duplicates,
            evidence_count=count,
            unavailable_methods=states.count(MethodStatus.UNAVAILABLE),
            failed_methods=states.count(MethodStatus.FAILED)
            + states.count(MethodStatus.TIMED_OUT),
            limited=len(results) > MAX_RESULTS or MethodStatus.LIMITED in states,
        )

    def cancel(self, job_id: UUID) -> DiscoverySnapshot:
        job = self._find(job_id)
        if job.status == JobStatus.RUNNING:
            job.status = JobStatus.CANCELLING
            job.stop.set()
            job.cancel.set()
        return self.snapshot(job_id)

    async def close(self) -> None:
        self._closed = True
        for job in self._jobs.values():
            if job.status == JobStatus.RUNNING:
                self.cancel(job.id)
        if self._task is not None:
            await self._task
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _find(self, job_id: UUID) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise JobNotFound from None

    async def _run(self, job: Job, scoped: DiscoveryProvider | None) -> None:
        cancel_signal = asyncio.create_task(job.cancel.wait())
        try:
            for method in job.methods:
                if job.stop.is_set():
                    method.status = MethodStatus.CANCELLED
                    continue
                remaining = job.started + self.job_timeout - monotonic()
                if remaining <= 0 or len(self._workers) >= WORKERS:
                    method.status = MethodStatus.TIMED_OUT
                    continue
                provider = (
                    scoped
                    if scoped is not None
                    else self.registry.providers.get(method.method)
                )
                if provider is None:
                    method.status = MethodStatus.UNAVAILABLE
                    continue
                timeout = min(self.method_timeout, remaining)
                started = monotonic()
                method.status = MethodStatus.RUNNING
                method.status = await self._method(
                    job, provider, cancel_signal, started + timeout
                )
                method.elapsed_ms = round((monotonic() - started) * 1000)
        finally:
            cancel_signal.cancel()
            await asyncio.gather(cancel_signal, return_exceptions=True)
            states = [method.status for method in job.methods]
            succeeded = sum(
                state in (MethodStatus.COMPLETED, MethodStatus.LIMITED)
                for state in states
            )
            if job.stop.is_set():
                job.status = JobStatus.CANCELLED
            elif all(state == MethodStatus.COMPLETED for state in states):
                job.status = JobStatus.COMPLETED
            elif succeeded or job.evidence:
                job.status = JobStatus.PARTIAL
            else:
                job.status = JobStatus.FAILED
            job.ended = monotonic()

    async def _method(
        self,
        job: Job,
        provider: DiscoveryProvider,
        cancel_signal: asyncio.Task[bool],
        deadline: float,
    ) -> MethodStatus:
        stop = Event()
        worker = asyncio.get_running_loop().run_in_executor(
            self._pool, collect, job, provider, stop, deadline
        )
        self._workers.add(worker)
        worker.add_done_callback(self._workers.discard)
        try:
            done, _ = await asyncio.wait(
                (worker, cancel_signal),
                timeout=max(0.0, deadline - monotonic()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if job.stop.is_set():
                return MethodStatus.CANCELLED
            return worker.result() if worker in done else MethodStatus.TIMED_OUT
        finally:
            stop.set()

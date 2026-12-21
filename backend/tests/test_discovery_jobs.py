import asyncio
from collections.abc import Callable, Iterable
from time import sleep
from uuid import uuid4

import pytest

from app.discovery.domain import (
    DiscoveryMethod,
    DiscoveryStatus,
    Evidence,
    ObjectKind,
    ProviderRegistry,
    ProviderUnavailable,
    SourceType,
)
from app.discovery.jobs import (
    DiscoveryJobs,
    DiscoverySnapshot,
    JobBusy,
    JobNotFound,
    JobStatus,
    MethodStatus,
)
from app.discovery.selection import ConsentRequired, DiscoveryMode, DiscoverySelection


class Provider:
    def __init__(
        self,
        method: DiscoveryMethod,
        run: Callable[[Callable[[], None]], Iterable[Evidence]],
    ) -> None:
        self.method, self.run = method, run

    def discover(self, checkpoint: Callable[[], None]) -> Iterable[Evidence]:
        return self.run(checkpoint)


def one(checkpoint: Callable[[], None]) -> Iterable[Evidence]:
    checkpoint()
    yield Evidence(
        method=DiscoveryMethod.PROCESSES,
        source_type=SourceType.POSTGRESQL,
        object_kind=ObjectKind.PROCESS,
        status=DiscoveryStatus.DETECTED,
        owner=7,
    )


def denied(_: Callable[[], None]) -> Iterable[Evidence]:
    raise ProviderUnavailable("sensitive path")


def broken(_: Callable[[], None]) -> Iterable[Evidence]:
    raise RuntimeError("sensitive diagnostic")


def slow(_: Callable[[], None]) -> Iterable[Evidence]:
    sleep(0.12)
    return ()


def request(*methods: DiscoveryMethod, consent: bool = True) -> DiscoverySelection:
    return DiscoverySelection(
        consent=consent, mode=DiscoveryMode.SELECTIVE, methods=methods
    )


async def finish(jobs: DiscoveryJobs, started: DiscoverySnapshot) -> DiscoverySnapshot:
    async with asyncio.timeout(3):
        while (result := jobs.snapshot(started.id)).status in (
            JobStatus.RUNNING,
            JobStatus.CANCELLING,
        ):
            await asyncio.sleep(0.005)
    return result


def test_partial_results_timeout_unavailable_and_redacted_failures() -> None:
    async def scenario() -> None:
        methods = tuple(DiscoveryMethod)[:4]
        manager = DiscoveryJobs(
            ProviderRegistry(
                Provider(method, run)
                for method, run in zip(
                    methods, (one, denied, slow, broken), strict=True
                )
            ),
            method_timeout=0.04,
        )
        try:
            with pytest.raises(ConsentRequired):
                manager.start(request(*methods, consent=False))
            with pytest.raises(JobNotFound):
                manager.snapshot(uuid4())
            started = manager.start(request(*methods))
            with pytest.raises(JobBusy):
                manager.start(request(*methods))
            result = await finish(manager, started)
            assert result.status == JobStatus.PARTIAL
            assert [item.status for item in result.methods] == [
                MethodStatus.COMPLETED,
                MethodStatus.UNAVAILABLE,
                MethodStatus.TIMED_OUT,
                MethodStatus.FAILED,
            ]
            assert (
                result.found == 1
                and result.failed_methods == 2
                and result.unavailable_methods == 1
            )
            assert "sensitive" not in result.model_dump_json()
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_cancellation_keeps_observed_results_and_allows_restart() -> None:
    def cancellable(checkpoint: Callable[[], None]) -> Iterable[Evidence]:
        yield from one(checkpoint)
        for _ in range(100):
            sleep(0.005)
            checkpoint()

    async def scenario() -> None:
        method = DiscoveryMethod.PROCESSES
        manager = DiscoveryJobs(ProviderRegistry((Provider(method, cancellable),)))
        try:
            started = manager.start(request(method))
            async with asyncio.timeout(2):
                while manager.snapshot(started.id).found == 0:
                    await asyncio.sleep(0.005)
            assert manager.cancel(started.id).status == JobStatus.CANCELLING
            completed = await finish(manager, started)
            assert completed.status == JobStatus.CANCELLED and completed.found == 1
            assert manager.cancel(started.id).status == JobStatus.CANCELLED
            assert manager.start(request(method)).id != started.id
        finally:
            await manager.close()

    asyncio.run(scenario())

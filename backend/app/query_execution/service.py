from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from threading import Event, RLock, Thread
from time import monotonic
from uuid import UUID, uuid4

from app.catalog import CatalogSnapshot, SchemaCatalog
from app.connections.domain import ConnectionKind
from app.connections.repository import ProfileConflict, ProfileNotFound
from app.connections.service import ConnectionManager
from app.connectors.domain import ProbeCode, ProbeInput
from app.connectors.worker import run_query
from app.query_execution.contracts import (
    MAX_RESULTS,
    QueryCode,
    QueryConfirmation,
    QueryFailure,
    QueryJob,
    QueryLimits,
    QueryPreview,
    QueryResult,
    VerifiedQuery,
)
from app.sql_guard.contracts import ValidationResult, ValidationStatus
from app.sql_guard.service import SqlGuard
from app.storage import StorageUnavailable

PREVIEW_TTL = 120
MAX_PREVIEWS = 16
MAX_RUNNING = 2
RESULT_TTL = 120


@dataclass(frozen=True)
class _Prepared:
    validation: ValidationResult
    snapshot: CatalogSnapshot
    query: VerifiedQuery = field(repr=False)
    expires: float
    read_check: bool


@dataclass
class _Job:
    id: UUID
    prepared: _Prepared
    cancelled: Event = field(default_factory=Event)
    worker: Thread | None = None
    result: QueryResult | None = None
    expires: float = 0


class QueryExecutor:
    """Internal sidecar use case. Only a live, single-use preview can authorize a job."""

    def __init__(
        self,
        profiles: ConnectionManager,
        catalog: SchemaCatalog,
        *,
        run: Callable[
            [ProbeInput, VerifiedQuery, Callable[[], bool], float], QueryResult
        ] = run_query,
    ) -> None:
        self._profiles = profiles
        self._catalog = catalog
        self._guard = SqlGuard(catalog)
        self._run = run
        self._lock = RLock()
        self._closed = False
        self._previews: dict[UUID, _Prepared] = {}
        self._jobs: dict[UUID, _Job] = {}

    def preview(
        self,
        source: UUID,
        sql: str,
        limits: QueryLimits = QueryLimits(),
        *,
        read_check_snapshot: CatalogSnapshot | None = None,
    ) -> QueryPreview:
        with self._lock:
            self._ensure_open()
        state = self._current(source)
        if state is None:
            raise QueryFailure(QueryCode.STALE_SCOPE)
        snapshot, evidence = state
        if read_check_snapshot is not None and snapshot is not read_check_snapshot:
            raise QueryFailure(QueryCode.STALE_SCOPE)
        window = (
            self._catalog.window_for(snapshot)
            if snapshot.dialect is ConnectionKind.SQL_SERVER
            else None
        )
        if evidence is None or (
            snapshot.dialect not in (ConnectionKind.SQLITE, ConnectionKind.POSTGRESQL)
            and window is None
        ):
            raise QueryFailure(QueryCode.UNSUPPORTED_SOURCE)
        decision = self._guard.validate(source, sql)
        validation = decision.result
        if decision.canonical_sql is None or validation.canonical_version is None:
            return QueryPreview(
                validation=validation,
                canonical_sql=None,
                limits=limits,
                expires_in_seconds=0,
            )
        expires = monotonic() + PREVIEW_TTL
        if window:
            expires = window.limit(expires)
        prepared = _Prepared(
            validation,
            snapshot,
            VerifiedQuery(
                sql=decision.canonical_sql,
                canonical_version=validation.canonical_version,
                evidence=evidence,
                publication=window.reference if window else None,
                objects=validation.used_objects,
                limits=limits,
            ),
            expires,
            read_check_snapshot is not None,
        )
        with self._lock:
            self._ensure_open()
            if not self._live(prepared):
                raise QueryFailure(QueryCode.STALE_SCOPE)
            self._prune()
            if len(self._previews) >= MAX_PREVIEWS:
                del self._previews[next(iter(self._previews))]
            self._previews[validation.validation_id] = prepared
        return QueryPreview(
            validation=validation,
            canonical_sql=decision.canonical_sql,
            limits=limits,
            expires_in_seconds=PREVIEW_TTL
            if not window
            else max(0, int(expires - monotonic())),
        )

    def start(
        self, confirmation: QueryConfirmation, *, read_check: bool = False
    ) -> QueryJob:
        with self._lock:
            self._ensure_open()
            self._prune()
            prepared = self._previews.get(confirmation.validation_id)
            if prepared is None or prepared.read_check != read_check:
                raise QueryFailure(QueryCode.PREVIEW_EXPIRED)
            info, query = prepared.validation, prepared.query
            if (
                not confirmation.consent
                or confirmation.source_id != info.source_id
                or confirmation.query_version != info.query_version
                or confirmation.canonical_version != query.canonical_version
                or confirmation.parameters != query.parameters
                or sha256(query.sql.encode("utf-8")).hexdigest()
                != query.canonical_version
            ):
                raise QueryFailure(QueryCode.CONFIRMATION_REQUIRED)
            if sum(job.result is None for job in self._jobs.values()) >= MAX_RUNNING:
                raise QueryFailure(QueryCode.BUSY)

            del self._previews[confirmation.validation_id]
            replay = self._guard.validate(info.source_id, query.sql)
            if (
                not self._live(prepared)
                or replay.result.status is not ValidationStatus.APPROVED
                or replay.canonical_sql != query.sql
                or replay.result.query_version != query.canonical_version
                or replay.result.canonical_version != query.canonical_version
                or replay.result.used_objects != query.objects
                or replay.result.guard_revision != info.guard_revision
                or replay.result.catalog_version != info.catalog_version
                or replay.result.policy_version != info.policy_version
                or replay.result.profile_revision != info.profile_revision
            ):
                raise QueryFailure(QueryCode.STALE_SCOPE)
            try:
                access = self._profiles.prepare_probe(
                    info.source_id, prepared.snapshot.profile_revision
                )
            except (ProfileConflict, ProfileNotFound, StorageUnavailable):
                raise QueryFailure(QueryCode.STALE_SCOPE) from None
            if not self._live(prepared, query.limits.timeout_seconds):
                raise QueryFailure(QueryCode.STALE_SCOPE)

            target = ProbeInput(
                access.record.profile.settings,
                access.record.path,
                access.record.identity,
                access.password,
            )
            if len(self._jobs) >= MAX_RESULTS:
                del self._jobs[
                    next(
                        key for key, job in self._jobs.items() if job.result is not None
                    )
                ]
            job = _Job(uuid4(), prepared)
            self._jobs[job.id] = job
            expires = monotonic() + query.limits.timeout_seconds
            job.worker = Thread(
                target=self._execute,
                args=(job, prepared, target, expires),
                name="queryflow-query",
                daemon=True,
            )
            try:
                job.worker.start()
            except RuntimeError:
                job.result = QueryResult(code=ProbeCode.INTERNAL_ERROR)
                job.expires = monotonic() + RESULT_TTL
            return QueryJob(id=job.id, result=job.result)

    def read(self, id: UUID, *, check_source: UUID | None = None) -> QueryJob | None:
        with self._lock:
            self._prune()
            job = self._jobs.get(id)
            if (
                job
                and check_source is not None
                and (
                    not job.prepared.read_check
                    or job.prepared.validation.source_id != check_source
                )
            ):
                return None
            if (
                job is not None
                and job.result is not None
                and job.result.code == ProbeCode.OK
            ):
                if not self._live(job.prepared):
                    job.result = QueryResult(code=QueryCode.STALE_SCOPE)
            return QueryJob(id=id, result=job.result) if job else None

    def cancel(self, id: UUID, *, check_source: UUID | None = None) -> QueryJob | None:
        with self._lock:
            self._prune()
            job = self._jobs.get(id)
            if job is None or (
                check_source is not None
                and (
                    not job.prepared.read_check
                    or job.prepared.validation.source_id != check_source
                )
            ):
                return None
            if job.result is None:
                job.cancelled.set()
            return self.read(id)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._previews.clear()
            jobs = tuple(self._jobs.values())
            for job in jobs:
                job.cancelled.set()
        for job in jobs:
            if job.worker is not None and job.worker.ident is not None:
                job.worker.join()
        with self._lock:
            self._jobs.clear()

    def _ensure_open(self) -> None:
        if self._closed:
            raise QueryFailure(QueryCode.CLOSED)

    def _prune(self) -> None:
        now = monotonic()
        self._previews = {
            key: p for key, p in self._previews.items() if p.expires > now
        }
        self._jobs = {
            key: job
            for key, job in self._jobs.items()
            if not job.expires or job.expires > now
        }

    def _current(self, source: UUID) -> tuple[CatalogSnapshot, str | None] | None:
        try:
            return self._catalog.execution_snapshot(source)
        except (ProfileNotFound, StorageUnavailable):
            return None

    def _live(self, prepared: _Prepared, budget: int = 0) -> bool:
        info = prepared.validation
        current = self._current(info.source_id)
        if current is None:
            return False
        snapshot, evidence = current
        if snapshot.dialect is ConnectionKind.SQL_SERVER:
            window = self._catalog.window_for(snapshot)
            if (
                not window
                or window.reference != prepared.query.publication
                or window.expires - monotonic() <= budget
            ):
                return False
        return (
            snapshot.version == prepared.snapshot.version == info.catalog_version
            and snapshot.scope_revision
            == prepared.snapshot.scope_revision
            == info.policy_version
            and snapshot.profile_revision
            == prepared.snapshot.profile_revision
            == info.profile_revision
            and snapshot.dialect is prepared.snapshot.dialect
            and evidence == prepared.query.evidence
        )

    def _execute(
        self, job: _Job, prepared: _Prepared, target: ProbeInput, expires: float
    ) -> None:
        def interrupted() -> bool:
            return job.cancelled.is_set() or not self._live(prepared)

        try:
            reply = self._run(target, prepared.query, interrupted, expires)
            result = QueryResult.checked(reply, prepared.query.limits)
        except Exception:
            result = QueryResult(code=ProbeCode.INTERNAL_ERROR)
        with self._lock:
            if result.code in {
                QueryCode.STALE_SCOPE,
                ProbeCode.FILE_CHANGED,
                ProbeCode.FILE_INVALID,
                ProbeCode.FILE_MISSING,
                ProbeCode.FILE_RESELECT,
            }:
                self._catalog.invalidate_execution_snapshot(
                    prepared.validation.source_id, prepared.snapshot
                )
            if not self._live(prepared):
                result = QueryResult(code=QueryCode.STALE_SCOPE)
            elif job.cancelled.is_set():
                result = QueryResult(code=ProbeCode.CANCELLED)
            elif monotonic() >= expires:
                result = QueryResult(code=ProbeCode.TIMEOUT)
            job.result = result
            job.expires = monotonic() + RESULT_TTL
            if prepared.query.publication and result.code == ProbeCode.OK:
                window = self._catalog.window_for(prepared.snapshot)
                if window is None or window.reference != prepared.query.publication:
                    job.result = QueryResult(code=QueryCode.STALE_SCOPE)
                else:
                    job.expires = window.limit(job.expires)

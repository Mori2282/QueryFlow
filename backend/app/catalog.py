from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from threading import Event, RLock, Thread
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import Field, StrictBool, field_validator

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    Revision,
)
from app.connections.repository import ProfileNotFound
from app.connections.service import ConnectionManager, ProbeVersion
from app.connectors.domain import IntrospectionResult, ProbeCode, ProbeInput
from app.connectors.metadata import (
    MAX_FIELDS,
    MAX_OBJECTS,
    MetadataModel,
    MetadataName,
    SchemaMetadata,
)
from app.connectors.worker import run_introspection
from app.query_execution import windows_admission
from app.query_execution.admission import AdmissionSession, AdmissionWindow
from app.query_execution.admission_contracts import AdmissionDenied, InventoryBinding

CATALOG_TTL = 15 * 60
MAX_CATALOGS = 12


class CatalogBusy(Exception):
    pass


class CatalogConsentRequired(Exception):
    pass


class CatalogConflict(Exception):
    pass


class CatalogScopeInvalid(Exception):
    pass


class CatalogStatus(StrEnum):
    RUNNING = "running"
    CANCELLING = "cancelling"
    READY = "ready"
    FAILED = "failed"
    STALE = "stale"


class CatalogRefresh(MetadataModel):
    revision: Revision
    schema_name: MetadataName | None
    consent: StrictBool

    @field_validator("schema_name")
    @classmethod
    def valid_schema(cls, name: str | None) -> str | None:
        if name is not None and "\0" in name:
            raise ValueError("Invalid schema")
        return name


class CatalogSelection(MetadataModel):
    relation: MetadataName
    columns: Annotated[
        tuple[MetadataName, ...], Field(min_length=1, max_length=MAX_FIELDS)
    ]


class CatalogScopeUpdate(MetadataModel):
    version: UUID
    scope_revision: UUID
    selection: Annotated[tuple[CatalogSelection, ...], Field(max_length=MAX_OBJECTS)]


class CatalogSnapshot(MetadataModel):
    source_id: UUID
    profile_revision: Revision
    dialect: ConnectionKind
    version: UUID
    scope_revision: UUID
    refreshed_at: datetime
    metadata: SchemaMetadata
    selection: tuple[CatalogSelection, ...]


class CatalogState(MetadataModel):
    operation_id: UUID
    status: CatalogStatus
    code: ProbeCode | None = None
    snapshot: CatalogSnapshot | None = None
    structure_changed: bool = False


@dataclass(frozen=True)
class _Grant:
    profile: ProfileSettings
    binding: InventoryBinding
    window: AdmissionWindow


@dataclass
class _Entry:
    state: CatalogState
    version: ProbeVersion
    cancelled: Event = field(default_factory=Event)
    expires: float = 0
    execution_evidence: str | None = field(default=None, repr=False)
    grant: _Grant | None = field(default=None, repr=False)


class SchemaCatalog:
    def __init__(
        self,
        profiles: ConnectionManager,
        run: Callable[
            [ProbeInput, str | None, Event], IntrospectionResult
        ] = run_introspection,
    ) -> None:
        self._profiles = profiles
        self._admissions = AdmissionSession(windows_admission.read_trusted)
        self._run = run
        self._lock = RLock()
        self._entries: dict[UUID, _Entry] = {}
        self._active: _Entry | None = None
        self._worker: Thread | None = None
        self._closed = False

    def read(self, source: UUID) -> CatalogState | None:
        state = self._local(source)
        if (
            state
            and state.snapshot
            and state.snapshot.dialect is ConnectionKind.SQL_SERVER
        ):
            self.window_for(state.snapshot)
            return self._local(source)
        return state

    def endpoint_available(self, source: UUID) -> bool:
        """A status hint only. Never creates or updates an execution grant."""
        profile = self._profiles.repository.get(source).profile
        if profile.settings.kind is not ConnectionKind.SQL_SERVER:
            return False
        try:
            self._admissions.endpoint(profile.settings, windows_admission.process_sid())
        except (AdmissionDenied, OSError):
            return False
        return True

    def window_for(self, snapshot: CatalogSnapshot) -> AdmissionWindow | None:
        source = snapshot.source_id
        with self._lock:
            entry = self._entries.get(source)
            if not entry or entry.state.snapshot is not snapshot or not entry.grant:
                return None
            grant = entry.grant
        # Never block the catalog lock on Win32. Recheck after the external read.
        try:
            window = self._admissions.check(
                grant.profile,
                windows_admission.process_sid(),
                grant.binding,
                expected=grant.window.reference,
            )
        except (AdmissionDenied, OSError):
            self.invalidate_execution_snapshot(source, snapshot)
            return None
        with self._lock:
            current = self._local(source)
            if current and current.snapshot is snapshot and entry.grant is grant:
                return window
        return None

    def _local(self, source: UUID) -> CatalogState | None:
        with self._lock:
            entry = self._entries.get(source)
            try:
                version = self._profiles.probe_version(source)
            except ProfileNotFound:
                self.invalidate(source)
                self._entries.pop(source, None)
                raise
            if entry is not None and (
                entry.version != version
                or (entry.expires and monotonic() >= entry.expires)
            ):
                self.invalidate(source)
            return entry.state if entry else None

    def invalidate(self, source: UUID) -> None:
        with self._lock:
            entry = self._entries.get(source)
            if entry is not None:
                entry.cancelled.set()
                entry.execution_evidence = None
                entry.grant = None
                entry.state = CatalogState(
                    operation_id=entry.state.operation_id, status=CatalogStatus.STALE
                )

    def execution_snapshot(
        self, source: UUID
    ) -> tuple[CatalogSnapshot, str | None] | None:
        with self._lock:
            state = self._local(source)
            if (
                state is None
                or state.status is not CatalogStatus.READY
                or state.snapshot is None
            ):
                return None
            return state.snapshot, self._entries[source].execution_evidence

    def invalidate_execution_snapshot(
        self, source: UUID, snapshot: CatalogSnapshot
    ) -> None:
        with self._lock:
            entry = self._entries.get(source)
            if (
                entry is not None
                and entry.state.snapshot is not None
                and entry.state.snapshot.version == snapshot.version
            ):
                self.invalidate(source)

    def refresh(self, source: UUID, value: CatalogRefresh) -> CatalogState:
        if not value.consent:
            raise CatalogConsentRequired
        with self._lock:
            if self._closed or self._active is not None:
                raise CatalogBusy
            access = self._profiles.prepare_probe(source, value.revision)
            previous = self._entries.pop(source, None)
            prior = (
                previous.state.snapshot
                if previous
                and previous.version == access.version
                and previous.expires > monotonic()
                else None
            )
            if len(self._entries) >= MAX_CATALOGS:
                del self._entries[next(iter(self._entries))]
            state = CatalogState(operation_id=uuid4(), status=CatalogStatus.RUNNING)
            entry = _Entry(state, access.version)
            self._entries[source] = entry
            settings = access.record.profile.settings
            if access.credential_unavailable:
                entry.state = self._failed(
                    entry, ProbeCode.CREDENTIAL_STORE_UNAVAILABLE
                )
            elif settings.auth is Authentication.PASSWORD and access.password is None:
                entry.state = self._failed(entry, ProbeCode.PASSWORD_REQUIRED)
            else:
                target = ProbeInput(
                    settings,
                    access.record.path,
                    access.record.identity,
                    access.password,
                )
                self._active = entry
                self._worker = Thread(
                    target=self._complete,
                    args=(
                        source,
                        entry,
                        target,
                        value.schema_name,
                        prior,
                        previous.execution_evidence
                        if prior is not None and previous
                        else None,
                        previous.grant if prior and previous else None,
                    ),
                    daemon=True,
                )
                try:
                    self._worker.start()
                except RuntimeError:
                    self._active = None
                    self._worker = None
                    entry.state = self._failed(entry, ProbeCode.INTERNAL_ERROR)
            return entry.state

    @staticmethod
    def _failed(entry: _Entry, code: ProbeCode) -> CatalogState:
        return CatalogState(
            operation_id=entry.state.operation_id,
            status=CatalogStatus.FAILED,
            code=code,
        )

    def _complete(
        self,
        source: UUID,
        entry: _Entry,
        target: ProbeInput,
        schema: str | None,
        prior: CatalogSnapshot | None,
        prior_evidence: str | None,
        prior_grant: _Grant | None,
    ) -> None:
        before = None
        grant = None
        try:
            if target.settings.kind is ConnectionKind.SQL_SERVER and schema:
                try:
                    _, before = self._admissions.endpoint(
                        target.settings, windows_admission.process_sid()
                    )
                except (AdmissionDenied, OSError):
                    pass
            result = self._run(target, schema, entry.cancelled)
            observed = result.sqlserver_binding
            if (
                before
                and observed
                and result.metadata
                and not result.metadata.partial
                and schema == result.metadata.schema_name == observed.schema_name
                and result.metadata.database == observed.database
                and len(result.metadata.relations) == 1
                and result.metadata.relations[0].name == observed.table
                and observed.inventory_sha256 == result.execution_evidence
            ):
                try:
                    after = self._admissions.check(
                        target.settings,
                        windows_admission.process_sid(),
                        observed,
                        expected=before.reference,
                    )
                    grant = _Grant(target.settings, observed, after)
                except (AdmissionDenied, OSError):
                    pass
        except Exception:
            result = IntrospectionResult(
                code=ProbeCode.INTERNAL_ERROR, elapsed_ms=0, metadata=None
            )
        with self._lock:
            try:
                if entry.state.status is CatalogStatus.STALE:
                    return
                current = self._local(source)
                if current is None or current.status is CatalogStatus.STALE:
                    return
                if entry.cancelled.is_set():
                    entry.state = self._failed(entry, ProbeCode.CANCELLED)
                elif result.code is not ProbeCode.OK:
                    entry.state = self._failed(entry, result.code)
                elif result.metadata is None:
                    entry.state = self._failed(entry, ProbeCode.INTERNAL_ERROR)
                else:
                    entry.grant = grant
                    self._save(
                        source,
                        entry,
                        target.settings.kind,
                        result.metadata,
                        prior,
                        result.execution_evidence,
                        prior_evidence,
                        (grant.window.reference if grant else None)
                        != (prior_grant.window.reference if prior_grant else None),
                    )
            except ProfileNotFound:
                pass
            except Exception:
                if entry.state.status is not CatalogStatus.STALE:
                    entry.state = self._failed(entry, ProbeCode.INTERNAL_ERROR)
            finally:
                self._active = None

    @staticmethod
    def _save(
        source: UUID,
        entry: _Entry,
        dialect: ConnectionKind,
        metadata: SchemaMetadata,
        prior: CatalogSnapshot | None,
        evidence: str | None = None,
        prior_evidence: str | None = None,
        publication_changed: bool = False,
    ) -> None:
        same = (
            prior is not None
            and prior.metadata == metadata
            and prior_evidence == evidence
            and not publication_changed
            and not metadata.partial
        )
        entry.execution_evidence = evidence
        snapshot = CatalogSnapshot(
            source_id=source,
            profile_revision=entry.version[0],
            dialect=dialect,
            version=prior.version if prior is not None and same else uuid4(),
            scope_revision=prior.scope_revision
            if prior is not None and same
            else uuid4(),
            refreshed_at=datetime.now(UTC),
            metadata=metadata,
            selection=prior.selection if prior is not None and same else (),
        )
        entry.state = CatalogState(
            operation_id=entry.state.operation_id,
            status=CatalogStatus.READY,
            snapshot=snapshot,
            structure_changed=prior is not None
            and (
                prior.metadata != metadata
                or prior_evidence != evidence
                or publication_changed
            ),
        )
        entry.expires = monotonic() + CATALOG_TTL

    def cancel(self, source: UUID, operation: UUID) -> CatalogState:
        with self._lock:
            state = self._local(source)
            if state is None or state.operation_id != operation:
                raise CatalogConflict
            if state.status is CatalogStatus.RUNNING:
                entry = self._entries[source]
                entry.cancelled.set()
                state = CatalogState(
                    operation_id=operation, status=CatalogStatus.CANCELLING
                )
                entry.state = state
            return state

    def set_scope(self, source: UUID, value: CatalogScopeUpdate) -> CatalogState:
        self.read(source)
        with self._lock:
            state = self._local(source)
            if (
                state is None
                or state.snapshot is None
                or state.snapshot.version != value.version
                or state.snapshot.scope_revision != value.scope_revision
            ):
                raise CatalogConflict
            snapshot = state.snapshot
            metadata = snapshot.metadata
            if metadata.schema_name is None or metadata.partial:
                raise CatalogScopeInvalid
            relations = {
                relation.name: {column.name for column in relation.columns}
                for relation in metadata.relations
            }
            selection: dict[str, set[str]] = {}
            for item in value.selection:
                columns = set(item.columns)
                if (
                    item.relation not in relations
                    or item.relation in selection
                    or not columns <= relations[item.relation]
                    or len(columns) != len(item.columns)
                ):
                    raise CatalogScopeInvalid
                selection[item.relation] = columns
            normalized = tuple(
                CatalogSelection(relation=relation, columns=tuple(sorted(columns)))
                for relation, columns in sorted(selection.items())
            )
            if normalized == snapshot.selection:
                return state
            snapshot = snapshot.model_copy(
                update={
                    "selection": normalized,
                    "scope_revision": uuid4(),
                }
            )
            state = state.model_copy(update={"snapshot": snapshot})
            self._entries[source].state = state
            return state

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for entry in self._entries.values():
                entry.cancelled.set()
            self._entries.clear()
            worker = self._worker
        if worker:
            worker.join(3)

"""State and clock checks for one trusted publication per process."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import UUID

from pydantic import Field

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.query_execution.admission_contracts import (
    ActiveAdmission,
    AdmissionDenied,
    Digest,
    InventoryBinding,
    Revocation,
    parse_document,
)


@dataclass(frozen=True)
class PublicationRef:
    publication_id: UUID
    generation: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
    digest: Digest = field(repr=False)


@dataclass(frozen=True)
class AdmissionWindow:
    """A check result, never a substitute for re-reading the policy."""

    reference: PublicationRef
    expires: float  # Monotonic upper bound, including across clock adjustments.

    def limit(self, existing_deadline: float) -> float:
        return min(self.expires, existing_deadline)


def _clock() -> tuple[datetime, float]:
    return datetime.now(UTC), monotonic()


class AdmissionSession:
    """One reader per process, shared across profiles. Deny without a trusted source."""

    def __init__(
        self,
        read_trusted: Callable[[], bytes | None] | None = None,
        *,
        clock: Callable[[], tuple[datetime, float]] = _clock,
    ) -> None:
        self._read = read_trusted
        self._clock = clock
        self._lock = Lock()
        self._last_time: tuple[datetime, float] | None = None
        self._highest = 0
        self._last_event: datetime | None = None
        self._seen: set[UUID] = set()
        self._current: PublicationRef | None = None
        self._expires: float | None = None

    def _observe(self) -> tuple[ActiveAdmission, AdmissionWindow, float]:
        # Serialize reading and observing so an older concurrent read cannot
        # overwrite the session's high-water mark. No catalog lock is needed.
        raw = self._read() if self._read is not None else None
        if raw is None:
            raise AdmissionDenied
        doc = parse_document(raw)
        ref = PublicationRef(
            doc.publication_id, doc.generation, sha256(raw).hexdigest()
        )
        if doc.generation > self._highest:
            self._highest = doc.generation
            reused = doc.publication_id in self._seen
            self._seen.add(doc.publication_id)
            self._current = None
            self._expires = None
            event = doc.revoked_at if isinstance(doc, Revocation) else doc.issued_at
            if self._last_event is not None and event < self._last_event:
                raise AdmissionDenied
            self._last_event = event
            if not reused and isinstance(doc, ActiveAdmission):
                self._current = ref
        if isinstance(doc, Revocation) or ref != self._current:
            raise AdmissionDenied

        now, tick = self._clock()
        if now.tzinfo is not UTC or not isfinite(tick):
            raise AdmissionDenied
        if self._last_time is not None:
            prior, prior_tick = self._last_time
            if now < prior or tick < prior_tick:
                raise AdmissionDenied
        self._last_time = now, tick
        expiry = tick + (doc.expires_at - now).total_seconds()
        if self._expires is None or expiry < self._expires:
            self._expires = expiry
        if now >= doc.expires_at or tick >= self._expires:
            raise AdmissionDenied
        return doc, AdmissionWindow(ref, self._expires), tick

    def endpoint(
        self,
        profile: ProfileSettings,
        process_sid: str,
        *,
        expected: PublicationRef | None = None,
        required_seconds: int = 0,
    ) -> tuple[ActiveAdmission, AdmissionWindow]:
        """Only for preflight. A physical observation is still required."""
        with self._lock:
            try:
                doc, window, tick = self._observe()
            except Exception:
                # Never fall back to a previously accepted generation after
                # losing trust, even if its old bytes subsequently reappear.
                self._current = None
                raise AdmissionDenied from None
            assert self._last_time is not None
            if (
                self._last_time[0] < doc.not_before
                or type(required_seconds) is not int
                or required_seconds < 0
                or window.expires - tick < required_seconds
                or (expected is not None and expected != window.reference)
                or type(profile) is not ProfileSettings
                or profile.kind is not ConnectionKind.SQL_SERVER
                or profile.auth is not Authentication.INTEGRATED
                or profile.tls is not TlsVerification.FULL
                or profile.instance is not None
                or profile.username is not None
                or profile.host != doc.host
                or type(profile.port) is not int
                or profile.port != doc.port
                or profile.database != doc.database
                or process_sid != doc.reader_sid
            ):
                raise AdmissionDenied
            return doc, window

    def check(
        self,
        profile: ProfileSettings,
        process_sid: str,
        binding: InventoryBinding,
        *,
        expected: PublicationRef | None = None,
        required_seconds: int = 0,
    ) -> AdmissionWindow:
        doc, window = self.endpoint(
            profile, process_sid, expected=expected, required_seconds=required_seconds
        )
        if (
            type(binding) is not InventoryBinding
            or type(binding.port) is not int
            or any(
                getattr(binding, key) != getattr(doc, key)
                for key in InventoryBinding.model_fields
            )
        ):
            raise AdmissionDenied
        return window

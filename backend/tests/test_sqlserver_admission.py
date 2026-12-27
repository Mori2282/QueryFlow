"""Synthetic, in-memory ADR 0015 v1 vectors. No Windows or SQL access."""

import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

import pytest

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.query_execution.admission import AdmissionSession, AdmissionWindow
from app.query_execution.admission_contracts import (
    ActiveAdmission,
    AdmissionDenied,
    InventoryBinding,
    Revocation,
    check_successor,
    parse_document,
    validity_end,
)

ISSUED = datetime(2030, 1, 1, tzinfo=UTC)
FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
SID = "S-1-5-21-1-2-3-1001"
IMAGE = "db70a08a618904824bf06f190556cbcab15a59c36d7efb7a18346d2ca2a464dc"
PROFILE = ProfileSettings(
    kind=ConnectionKind.SQL_SERVER,
    name="Synthetic",
    auth=Authentication.INTEGRATED,
    tls=TlsVerification.FULL,
    host="LOCALHOST",
    port=14330,
    database="example",
    timeout_seconds=5,
)
TARGET = InventoryBinding.model_validate(
    {
        "host": "localhost",
        "port": 14330,
        "database": "example",
        "schema": "sales",
        "table": "items",
        "serverName": "host",
        "databaseUser": "reader",
        "databaseGuid": "01234567-89ab-4cde-8fab-0123456789ab",
        "readerSid": SID,
        "inventorySha256": IMAGE,
    }
)


def document(*, revoked: bool = False, **changes: object) -> bytes:
    record: dict[str, object] = dict(
        formatVersion=1,
        policyVersion=1,
        publicationId=FIRST,
        generation=1,
    )
    if revoked:
        record.update(state="revoked", generation=2, revokedAt="2030-01-01T00:01:00Z")
    else:
        record.update(TARGET.model_dump(mode="json"))
        record.update(
            state="active",
            issuedAt="2030-01-01T00:00:00Z",
            notBefore="2030-01-01T00:00:00Z",
            expiresAt="2030-01-02T00:00:00Z",
        )
    record.update(changes)
    return json.dumps(record, separators=(",", ":")).encode()


class Fixture:
    def __init__(self) -> None:
        self.raw: bytes | None = document()
        self.now = ISSUED
        self.tick = 10.0
        self.session = AdmissionSession(
            lambda: self.raw, clock=lambda: (self.now, self.tick)
        )

    def check(
        self, budget: int = 0, prior: AdmissionWindow | None = None
    ) -> AdmissionWindow:
        return self.session.check(
            PROFILE,
            SID,
            TARGET,
            required_seconds=budget,
            expected=prior.reference if prior else None,
        )


@pytest.fixture
def source() -> Fixture:
    return Fixture()


def test_v1_required_expiry_and_exact_byte_identity(source: Fixture) -> None:
    active = parse_document(document())
    assert isinstance(active, ActiveAdmission)
    assert active.expires_at == validity_end(ISSUED) == ISSUED + timedelta(hours=24)
    assert parse_document(active.model_dump_json().encode()) == active
    assert SID not in repr(active) and IMAGE not in repr(active)
    ref = source.check().reference
    assert ref.digest == sha256(document()).hexdigest() and ref.publication_id == UUID(
        FIRST
    )
    assert ref.generation == 1
    for key in active.model_dump():
        fields = active.model_dump(mode="json")
        del fields[key]
        with pytest.raises(AdmissionDenied):
            parse_document(json.dumps(fields).encode())
    assert isinstance(parse_document(document(revoked=True)), Revocation)


@pytest.mark.parametrize(
    "changes",
    [
        {"formatVersion": True},
        {"formatVersion": 0},
        {"formatVersion": 2},
        {"policyVersion": 1.0},
        {"policyVersion": "1"},
        {"policyVersion": 2},
        {"generation": False},
        {"generation": 0},
        {"generation": 2**63},
        {"publicationId": FIRST.replace("-", "")},
        {"publicationId": str(UUID(int=0))},
        {"state": "unknown"},
        {"expiresAt": None},
        {"issuedAt": 123},
        {"issuedAt": "2030-01-01T00:00:00+00:00"},
        {"issuedAt": "2030-02-29T00:00:00Z"},
        {"notBefore": "2029-12-31T23:59:59Z"},
        {"notBefore": "2030-01-02T00:00:00Z"},
        {"expiresAt": "2030-01-08T00:00:01Z"},
        {"host": "LOCALHOST"},
        {"host": "localhost."},
        {"host": "localhost,14330"},
        {"host": "[::1]"},
        {"database": "example "},
        {"schema": "sales.*"},
        {"table": "dbo.items"},
        {"port": "14330"},
        {"port": 65536},
        {"serverName": "host;other"},
        {"databaseGuid": str(UUID(int=0))},
        {"readerSid": "S-1-5-18"},
        {"readerSid": SID + "-1"},
        {"readerSid": SID + "0000000"},
        {"databaseUser": "reader\n"},
        {"inventorySha256": IMAGE.upper()},
        {"inventorySha256": "a" * 63},
        {"instance": "other"},
        {"tls": False},
        {"revokedAt": "2030-01-01T00:00:00Z"},
        {"sql": "SELECT 1"},
        {"policy_version": 1},
    ],
)
def test_closed_wire_schema(changes: dict[str, object]) -> None:
    with pytest.raises(AdmissionDenied):
        parse_document(json.dumps(json.loads(document()) | changes).encode())


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"\xff",
        b"\xef\xbb\xbf" + document(),
        b"null",
        b"[]",
        b"{}" + document(),
        b"[" * 2000 + b"]" * 2000,
        document()[:-1],
        document()[:-1] + b',"\\u0070ort":14330}',
        document()[:-1] + b',"generation":1}',
        document(revoked=True, inventorySha256=IMAGE),
        document(revoked=True, revokedAt="2030-01-01"),
        document().replace(b"localhost", rb"\ud800"),
    ],
)
def test_corrupt_input_has_no_sensitive_error(raw: bytes) -> None:
    with pytest.raises(AdmissionDenied) as err:
        parse_document(raw)
    assert str(err.value) == "admission_denied" and err.value.__context__ is None


def test_maximum_sizes_and_lifetimes() -> None:
    raw = document(expiresAt="2030-01-08T00:00:00Z").ljust(8192)
    active = parse_document(raw)
    assert isinstance(active, ActiveAdmission)
    assert active.expires_at == validity_end(ISSUED, timedelta(days=7))
    with pytest.raises(AdmissionDenied):
        parse_document(raw + b" ")
    for invalid in (
        timedelta(0),
        timedelta(days=7, seconds=1),
        timedelta(microseconds=1),
    ):
        with pytest.raises(ValueError):
            validity_end(ISSUED, invalid)


def test_transition_rules_do_not_treat_reread_as_new_issue() -> None:
    active = document()
    revoked = document(revoked=True)
    renewed = document(
        generation=3,
        publicationId=SECOND,
        issuedAt="2030-01-01T00:01:00Z",
        notBefore="2030-01-01T00:01:00Z",
    )
    check_successor(active, revoked)
    check_successor(active, renewed)
    check_successor(revoked, renewed)
    for old, new in (
        (active, active),
        (renewed, revoked),
        (active, document(generation=2)),
        (revoked, document(generation=3)),
        (active, document(revoked=True, publicationId=SECOND)),
        (revoked, document(revoked=True, generation=3)),
        (revoked, document(generation=3, publicationId=SECOND)),
    ):
        with pytest.raises(AdmissionDenied):
            check_successor(old, new)


def test_not_before_full_job_budget_and_expiry(source: Fixture) -> None:
    source.raw = document(notBefore="2030-01-01T00:01:00Z")
    with pytest.raises(AdmissionDenied):
        source.check()
    source.now += timedelta(minutes=1)
    source.tick += 60
    prior = source.check()
    assert prior.limit(source.tick + 120) == source.tick + 120
    source.now += timedelta(seconds=86400 - 60 - 15)
    source.tick += 86400 - 60 - 15
    assert source.check(15, prior).limit(source.tick + 120) == source.tick + 15
    with pytest.raises(AdmissionDenied):
        source.check(16, prior)
    source.now += timedelta(seconds=15)
    with pytest.raises(AdmissionDenied):
        source.check()
    source.now = ISSUED
    with pytest.raises(AdmissionDenied):
        source.check()


def test_clock_stall_cannot_extend_admission(source: Fixture) -> None:
    first = source.check()
    source.tick += 3600
    assert source.check(prior=first) == first
    source.tick = first.expires
    with pytest.raises(AdmissionDenied):
        source.check()


@pytest.mark.parametrize("clock", ["wall", "ticks", "nan", "naive"])
def test_uncertain_clock_fails_closed(source: Fixture, clock: str) -> None:
    source.now += timedelta(seconds=2)
    source.check()
    if clock == "wall":
        source.now -= timedelta(seconds=1)
    elif clock == "ticks":
        source.tick -= 1
    elif clock == "nan":
        source.tick = float("nan")
    else:
        source.now = source.now.replace(tzinfo=None)
    with pytest.raises(AdmissionDenied):
        source.check()


def test_renewal_and_revocation_invalidate_references(source: Fixture) -> None:
    first = source.check()
    assert first == source.check(prior=first)
    source.now += timedelta(minutes=1)
    source.raw = document(revoked=True)
    for _ in range(2):
        with pytest.raises(AdmissionDenied):
            source.check()
    source.raw = document()
    with pytest.raises(AdmissionDenied):
        source.check()
    source.raw = document(
        generation=3,
        publicationId=SECOND,
        issuedAt="2030-01-01T00:01:00Z",
        notBefore="2030-01-01T00:01:00Z",
    )
    with pytest.raises(AdmissionDenied):
        source.check(prior=first)
    second = source.check()
    assert second.reference != first.reference
    source.raw = document(
        generation=4,
        publicationId=FIRST,
        issuedAt="2030-01-01T00:01:00Z",
        notBefore="2030-01-01T00:01:00Z",
    )
    with pytest.raises(AdmissionDenied):
        source.check()


@pytest.mark.parametrize(
    "bad", [None, b"", document() + b" ", document(port=1234), document(generation=2)]
)
def test_no_fallback_or_replay_after_loss(source: Fixture, bad: bytes | None) -> None:
    first = source.check()
    source.raw = bad
    with pytest.raises(AdmissionDenied):
        source.check(prior=first)
    source.raw = document()
    with pytest.raises(AdmissionDenied):
        source.check()


def test_no_source_or_failed_read() -> None:
    def inaccessible() -> bytes:
        raise PermissionError("fixture")

    for session in (AdmissionSession(), AdmissionSession(inaccessible)):
        with pytest.raises(AdmissionDenied, match="^admission_denied$"):
            session.check(PROFILE, SID, TARGET)


def test_fresh_process_rejects_mismatched_bytes_even_with_same_id(
    source: Fixture,
) -> None:
    first = source.check()
    independent = Fixture()
    independent.raw = document() + b" "
    with pytest.raises(AdmissionDenied):
        independent.check(prior=first)
    assert independent.check().reference.digest != first.reference.digest


def test_no_backdating_across_revocation_or_first_observation(source: Fixture) -> None:
    source.now += timedelta(hours=1)
    source.raw = document(revoked=True)
    with pytest.raises(AdmissionDenied):
        source.check()
    source.raw = document(generation=3, publicationId=SECOND)
    with pytest.raises(AdmissionDenied):
        source.check()


def test_newer_pending_document_supersedes_old_immediately(source: Fixture) -> None:
    prior = source.check()
    source.raw = document(
        generation=2, publicationId=SECOND, notBefore="2030-01-01T00:01:00Z"
    )
    with pytest.raises(AdmissionDenied):
        source.check()
    source.now += timedelta(minutes=1)
    with pytest.raises(AdmissionDenied):
        source.check(prior=prior)
    assert source.check().reference.generation == 2
    source.raw = document()
    with pytest.raises(AdmissionDenied):
        source.check()


def test_binding_checks_every_identity_field_and_process_sid(source: Fixture) -> None:
    for key in InventoryBinding.model_fields:
        with pytest.raises(AdmissionDenied):
            source.session.check(PROFILE, SID, TARGET.model_copy(update={key: None}))
    with pytest.raises(AdmissionDenied):
        source.session.check(PROFILE, SID + "1", TARGET)
    for key, value in dict(
        kind=ConnectionKind.POSTGRESQL,
        auth=Authentication.PASSWORD,
        tls=TlsVerification.NONE,
        host="127.0.0.1",
        port=1433,
        database="Example",
        instance="named",
        username="other",
    ).items():
        with pytest.raises(AdmissionDenied):
            source.session.check(PROFILE.model_copy(update={key: value}), SID, TARGET)
    assert source.check().reference.generation == 1

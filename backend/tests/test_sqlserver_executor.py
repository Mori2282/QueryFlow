"""Policy and transport regressions. Real ODBC checks live in sqlserver_reader_qa."""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from threading import Event
from time import monotonic
from typing import Any, cast

import pytest
from test_sqlserver_admission import SID
from test_sqlserver_admission import TARGET as BINDING

from administration.publisher import issue
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors import sqlserver_policy as policy
from app.connectors.domain import Deadline, ProbeCode, ProbeFailure, ProbeInput
from app.connectors.metadata import SchemaMetadata
from app.connectors.sqlserver import OdbcConnection, OdbcDriver, SqlServerConnector
from app.connectors.worker import run_query
from app.query_execution import windows_admission
from app.query_execution.admission import PublicationRef
from app.query_execution.admission_contracts import InventoryBinding, parse_document
from app.query_execution.contracts import (
    QueryCode,
    QueryFailure,
    QueryLimits,
    QueryResult,
    VerifiedQuery,
)
from app.query_execution.sqlserver import execute_sqlserver
from app.sql_guard.contracts import UsedRelation


@pytest.fixture
def metadata() -> SchemaMetadata:
    return SchemaMetadata.model_validate(
        {
            "database": "example",
            "schema_name": "sales",
            "schemas": ["sales"],
            "partial": False,
            "relations": [
                {
                    "name": "items",
                    "kind": "table",
                    "comment": None,
                    "dependency": "standalone",
                    "columns": [
                        {
                            "name": n,
                            "data_type": "int",
                            "nullable": False,
                            "comment": None,
                            "origin": o,
                        }
                        for n, o in (
                            ("id", "stored"),
                            ("amount", "stored"),
                            ("derived", "computed"),
                        )
                    ],
                    "primary_key": {"name": "pk", "columns": ["id"]},
                    "indexes": [],
                    "unique_keys": [],
                    "foreign_keys": [],
                }
            ],
        }
    )


class Image:
    def __init__(self) -> None:
        self.parts: dict[str, list[list[Any]]] = {
            policy._READER: [["reader"]],
            policy._IDENTITY: [
                [
                    "host",
                    "17",
                    14330,
                    5,
                    "example",
                    "guid",
                    "Cyrillic_General_CI_AS",
                    8,
                    "reader",
                    "sid",
                ]
            ],
            policy._GRANTS: [
                ["G", "CONNECT", 0, 0, 0],
                ["G", "VIEW DEFINITION", 0, 0, 0],
                ["G", "SELECT", 1, 111, 0],
            ],
            policy._TABLE: [
                [7, "sales", 111, "items", "created", "modified", 1, "pk", 101, 102, 1]
            ],
            policy._COLUMNS: [
                [1, "id", False, False, None, None, 1],
                [2, "amount", False, False, None, None, 1],
                [3, "derived", False, True, "([amount]+(1))", False, 1],
            ],
        }

    def __call__(self, sql: str, values: tuple[object, ...]) -> list[list[Any]]:
        return self.parts[sql]


def test_dba_and_reader_inventory_v1_vector(metadata: SchemaMetadata) -> None:
    image = Image()
    identity = image.parts[policy._IDENTITY][0]
    identity[5] = "01234567-89AB-4CDE-8FAB-0123456789AB"
    # Synthetic Windows account S-1-5-21-1-2-3-1001.
    identity[9] = "010500000000000515000000010000000200000003000000E9030000"
    expected = "db70a08a618904824bf06f190556cbcab15a59c36d7efb7a18346d2ca2a464dc"
    assert policy.inventory(image, metadata, "reader") == expected
    assert policy.evidence(image, metadata) == expected
    reader = policy.binding(image, metadata, "localhost")
    assert reader == policy.binding(
        image, metadata, "localhost", inspected_user="reader"
    )
    assert reader.inventory_sha256 == expected
    assert reader.reader_sid == "S-1-5-21-1-2-3-1001"
    assert str(reader.database_guid) == identity[5].lower()
    assert (reader.server_name, reader.port) == ("host", 14330)
    assert (reader.database, reader.schema_name, reader.table) == (
        "example",
        "sales",
        "items",
    )


@pytest.mark.parametrize(
    "part",
    [policy._READER, policy._IDENTITY, policy._TABLE, policy._COLUMNS, policy._GRANTS],
)
def test_filtered_catalog_is_not_evidence(metadata: SchemaMetadata, part: str) -> None:
    image = Image()
    assert policy.evidence(image, metadata)
    image.parts[part].pop()
    assert policy.evidence(image, metadata) is None


@pytest.mark.parametrize(
    ("part", "index", "field", "value"),
    [
        (policy._IDENTITY, 0, 5, "new guid"),
        (policy._IDENTITY, 0, 9, "new sid"),
        (policy._TABLE, 0, 8, 303),
        (policy._TABLE, 0, 9, 404),
        (policy._TABLE, 0, 2, 222),
        (policy._COLUMNS, 1, 0, 9),
        (policy._COLUMNS, 1, 6, 0),
        (policy._COLUMNS, 1, 3, None),
        (policy._COLUMNS, 2, 4, "(dbo.fn([id]))"),
        (policy._COLUMNS, 2, 4, None),
        (policy._COLUMNS, 2, 4, "([derived]+(1))"),
        (policy._COLUMNS, 2, 5, True),
        (policy._GRANTS, 2, 0, "W"),
        (policy._GRANTS, 2, 4, 1),
        (policy._GRANTS, 2, 1, "UPDATE"),
    ],
)
def test_changed_inventory_cannot_reuse_pin(
    metadata: SchemaMetadata, part: str, index: int, field: int, value: object
) -> None:
    image = Image()
    pin = policy.evidence(image, metadata)
    assert pin
    image.parts[part][index][field] = value
    assert policy.evidence(image, metadata) != pin


SQL = "SELECT [items].[id] FROM [sales].[items] ORDER BY [id]"
TARGET = ProbeInput(
    ProfileSettings(
        kind=ConnectionKind.SQL_SERVER,
        name="Fixture",
        auth=Authentication.INTEGRATED,
        tls=TlsVerification.FULL,
        host="127.0.0.1",
        port=14330,
        database="example",
        timeout_seconds=5,
    ),
    None,
    None,
    None,
)
OBSERVED = BINDING.model_copy(
    update={"host": "127.0.0.1", "inventory_sha256": "1" * 64}
)
RAW = issue(OBSERVED, None, datetime.now(UTC).replace(microsecond=0))
REF = PublicationRef(parse_document(RAW).publication_id, 1, sha256(RAW).hexdigest())
QUERY = VerifiedQuery(
    publication=REF,
    sql=SQL,
    canonical_version=sha256(SQL.encode()).hexdigest(),
    evidence="1" * 64,
    objects=(UsedRelation(schema_name="sales", relation="items", columns=("id",)),),
    limits=QueryLimits(),
)


class Session:
    Error = OSError
    description = (("id", int),)

    def __init__(self) -> None:
        self.statements: list[str] = []
        self.closed = False
        self.cancelled = Event()
        self.block = False
        self.rows: Iterator[tuple[object, ...] | None] = iter([(1,), (2,), None])

    @contextmanager
    def open(self, *args: object) -> Iterator[tuple[OdbcConnection, OdbcDriver]]:
        try:
            yield cast(OdbcConnection, self), cast(OdbcDriver, self)
        finally:
            self.closed = True

    def cursor(self) -> "Session":
        return self

    def execute(self, sql: str) -> None:
        self.statements.append(sql)
        if sql == SQL and self.block:
            assert self.cancelled.wait(1)
            raise OSError("HY008")

    def fetchone(self) -> object:
        return next(self.rows)

    def nextset(self) -> bool:
        return False

    def cancel(self) -> None:
        self.cancelled.set()

    def close(self) -> None:
        pass


@pytest.fixture
def db(metadata: SchemaMetadata, monkeypatch: pytest.MonkeyPatch) -> Session:
    session = Session()
    monkeypatch.setattr(windows_admission, "read_trusted", lambda: RAW)
    monkeypatch.setattr(windows_admission, "process_sid", lambda: SID)
    monkeypatch.setattr(SqlServerConnector, "_connection", session.open)

    def inspect(
        self: SqlServerConnector, connection: OdbcConnection, *args: object
    ) -> tuple[SchemaMetadata, InventoryBinding]:
        assert connection is cast(OdbcConnection, session)
        assert session.statements[-1].endswith("BEGIN TRANSACTION")
        return metadata, OBSERVED

    monkeypatch.setattr(SqlServerConnector, "snapshot", inspect)
    return session


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"evidence": "0" * 64}, QueryCode.STALE_SCOPE),
        ({"sql": SQL + " "}, QueryCode.CONFIRMATION_REQUIRED),
        ({"objects": ()}, QueryCode.UNSUPPORTED_SOURCE),
        (
            {
                "objects": (
                    UsedRelation(
                        schema_name="sales", relation="items", columns=("derived",)
                    ),
                )
            },
            QueryCode.STALE_SCOPE,
        ),
    ],
)
def test_refuse_before_submit(
    db: Session, change: dict[str, Any], code: QueryCode
) -> None:
    with pytest.raises(QueryFailure, match=code):
        execute_sqlserver(
            TARGET,
            QUERY.model_copy(update=change),
            Deadline(monotonic() + 3, lambda: False),
        )
    assert not any(sql.startswith("SELECT") for sql in db.statements)
    assert not db.statements or db.closed


def test_unprovisioned_worker_denies_sql_server_before_connecting() -> None:
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        target = ProbeInput(
            TARGET.settings.model_copy(update={"port": reserved.getsockname()[1]})
        )
        result = run_query(
            target,
            QUERY.model_copy(update={"publication": None}),
            lambda: False,
            monotonic() + 10,
        )
    assert result.code == QueryCode.UNSUPPORTED_SOURCE
    assert not result.rows


@pytest.mark.parametrize("valid_checks", [0, 1, 2])
def test_independent_worker_checks(
    db: Session, monkeypatch: pytest.MonkeyPatch, valid_checks: int
) -> None:
    reads = iter([RAW] * valid_checks + [b"invalid"])
    monkeypatch.setattr(windows_admission, "read_trusted", lambda: next(reads))
    with pytest.raises(QueryFailure, match=QueryCode.STALE_SCOPE):
        execute_sqlserver(
            TARGET,
            VerifiedQuery.model_validate_json(QUERY.model_dump_json()),
            Deadline(monotonic() + 3, lambda: False),
        )
    assert db.closed == (valid_checks > 0)
    assert (SQL in db.statements) == (valid_checks == 2)


@pytest.mark.parametrize("limit", [1, 2])
def test_exact_batch_and_cutoff(db: Session, limit: int) -> None:
    query = QUERY.model_copy(update={"limits": QueryLimits(rows=limit)})
    result = execute_sqlserver(TARGET, query, Deadline(monotonic() + 3, lambda: False))
    assert result.code == ProbeCode.OK and result.rows == ((1,), (2,))[:limit]
    assert result.truncated == db.cancelled.is_set() == (limit == 1)
    assert db.statements[1:] == [SQL, "ROLLBACK TRANSACTION"] and db.closed


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_odbc_exact_result_bytes(db: Session, delta: int) -> None:
    text = "данные" * 20
    expected = QueryResult(code=ProbeCode.OK, columns=("id",), rows=((text,),))
    budget = len(expected.model_dump_json().encode()) + delta
    db.rows = iter([(text,), None])
    query = QUERY.model_copy(update={"limits": QueryLimits(result_bytes=budget)})
    result = execute_sqlserver(TARGET, query, Deadline(monotonic() + 3, lambda: False))
    assert result.code == ProbeCode.OK and result.truncated == (delta < 0)
    assert result.rows == (() if delta < 0 else expected.rows)
    assert len(result.model_dump_json().encode()) <= budget


@pytest.mark.parametrize("cancel", [False, True])
def test_cancel_inflight_without_rows(db: Session, cancel: bool) -> None:
    db.block = True
    deadline = Deadline(monotonic() + 0.2, lambda: cancel and SQL in db.statements)
    with pytest.raises(
        ProbeFailure, match=ProbeCode.CANCELLED if cancel else ProbeCode.TIMEOUT
    ):
        execute_sqlserver(TARGET, QUERY, deadline)
    assert db.cancelled.is_set() and db.closed

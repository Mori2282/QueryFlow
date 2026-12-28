"""Fixed metadata inspection. No fixture setup, arbitrary SQL or grant management."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from administration.diagnostics import Diagnostic, Stage, stage
from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import Deadline, ProbeInput
from app.connectors.server_metadata import SQLSERVER_METADATA, Read, Rows, read_metadata
from app.connectors.sqlserver import OdbcConnection, SqlServerConnector
from app.connectors.sqlserver_policy import _READER, binding
from app.query_execution.admission_contracts import AdmissionDenied, InventoryBinding
from app.query_execution.windows_admission import process_sid


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    database: str
    instance: str
    schema: str
    table: str
    user: str
    local_account: str

    def profile(self) -> ProfileSettings:
        return ProfileSettings(
            name="DBA inventory",
            kind=ConnectionKind.SQL_SERVER,
            host=self.host,
            port=self.port,
            database=self.database,
            auth=Authentication.INTEGRATED,
            tls=TlsVerification.FULL,
            timeout_seconds=10,
        )


# The deployment tuple is reviewed by the operator. Never loaded from a profile.
QA = Target(
    "127.0.0.1",
    14330,
    "QueryFlowTest",
    "QUERYFLOW_QA",
    "qf_fixture",
    "sample",
    "qf_reader",
    "QueryFlowQaReader",
)

_ENDPOINT = """
SELECT CONVERT(sysname,SERVERPROPERTY('InstanceName')),DB_NAME(),
  CONVERT(int,CONNECTIONPROPERTY('local_tcp_port')),IS_SRVROLEMEMBER('sysadmin'),
  CONVERT(varchar(16),DATABASEPROPERTYEX(DB_NAME(),'Updateability'))
"""

_DBA = r"""
SELECT u.name FROM sys.database_principals u
JOIN sys.server_principals p ON p.sid=u.sid AND p.type='U' AND p.is_disabled=0
WHERE u.name=? AND u.type='U'
 AND p.name=CONVERT(sysname,SERVERPROPERTY('MachineName'))+N'\' + ?
 AND IS_SRVROLEMEMBER('sysadmin')=1
 AND NOT EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id=p.principal_id)
 AND NOT EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id=p.principal_id
   AND NOT (state='G' AND class=100 AND permission_name='CONNECT SQL'))
 AND NOT EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE original_security_id=p.sid OR security_id=p.sid)
 AND NOT EXISTS (SELECT 1 FROM sys.plan_guides)
 AND NOT EXISTS (SELECT 1 FROM sys.security_policies)
 AND NOT EXISTS (SELECT 1 FROM sys.security_predicates)
 AND NOT EXISTS (SELECT 1 FROM sys.sql_expression_dependencies
   WHERE referenced_id IS NULL OR referenced_id<>referencing_id
     OR referencing_class<>1 OR referenced_class<>1 OR referenced_server_name IS NOT NULL
     OR referenced_database_name IS NOT NULL OR is_ambiguous=1 OR is_caller_dependent=1)
 AND NOT EXISTS (SELECT 1 FROM sys.database_permissions
   WHERE grantee_principal_id=USER_ID('public') AND NOT (state='G' AND
     ((class=1 AND major_id<0 AND permission_name='SELECT')
       OR (class=0 AND permission_name IN ('VIEW ANY COLUMN ENCRYPTION KEY DEFINITION',
                                            'VIEW ANY COLUMN MASTER KEY DEFINITION')))))
"""


def _command(db: OdbcConnection, command: str) -> None:
    with closing(db.cursor()) as cursor:
        cursor.execute(command)


@contextmanager
def _transaction(
    target: Target, admin: bool
) -> Iterator[tuple[Read, Deadline, OdbcConnection]]:
    deadline = Deadline(monotonic() + 15, lambda: False)
    adapter = SqlServerConnector()
    with (
        stage(Stage.CONNECTION),
        adapter._connection(ProbeInput(target.profile()), deadline) as (db, driver),
    ):
        read = adapter.reader(db, driver, deadline)
        with stage(Stage.ENDPOINT):
            (row,) = read(_ENDPOINT, ())
            instance, database, port, role, mode = row
            if (instance, database, port) != (
                target.instance,
                target.database,
                target.port,
            ):
                raise AdmissionDenied
            if role != int(admin):
                raise Diagnostic(Stage.ROLE)
            if mode != "READ_ONLY":
                raise Diagnostic(Stage.MODE)
        with stage(Stage.TRANSACTION):
            _command(db, "BEGIN TRANSACTION")
        try:
            yield read, deadline, db
            deadline.remaining()
        finally:
            with stage(Stage.TRANSACTION):
                _command(db, "ROLLBACK TRANSACTION")


def inspect(target: Target, *, admin: bool) -> InventoryBinding:
    with _transaction(target, admin) as (read, deadline, db):

        def policy_read(sql: str, values: tuple[object, ...]) -> Rows:
            if sql != _READER:
                return read(sql, values)
            with stage(Stage.READER):
                rows = read(sql, values)
                if len(rows) != 1 or not rows[0][0]:
                    raise AdmissionDenied
                return rows

        def capture() -> InventoryBinding:
            with stage(Stage.METADATA):
                meta = read_metadata(
                    read, SQLSERVER_METADATA, target.database, target.schema, deadline
                )
                if meta.partial:
                    raise AdmissionDenied
            with stage(Stage.INVENTORY):
                result = binding(
                    policy_read,
                    meta,
                    target.host,
                    inspected_user=target.user if admin else None,
                )
            if (
                result.table != target.table
                or result.port != target.port
                or result.database_user != target.user
            ):
                raise Diagnostic(Stage.TARGET)
            return result

        if not admin:
            observed = capture()
            with stage(Stage.TOKEN):
                if observed.reader_sid != process_sid():
                    raise Diagnostic(Stage.SID)
            return observed

        if [tuple(row) for row in read(_DBA, (target.user, target.local_account))] != [
            (target.user,)
        ]:
            raise Diagnostic(Stage.DBA)
        full = capture()
        # The inspected user is already a strict v1 identifier. Never impersonate
        # a caller-provided login or issue a data query in this session.
        _command(db, "EXECUTE AS USER = '" + full.database_user + "'")
        try:
            if capture() != full:
                raise Diagnostic(Stage.DBA)
        finally:
            _command(db, "REVERT")
        return full


def receipt(observed: InventoryBinding, challenge: str) -> str:
    """Compare over the operator's authenticated channel. Not a signature."""
    return sha256(
        b"QueryFlow/reader/v1\0"
        + bytes.fromhex(challenge)
        + observed.model_dump_json().encode()
    ).hexdigest()

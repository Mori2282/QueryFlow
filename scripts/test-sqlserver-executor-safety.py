"""Check SQL Server concurrency and metadata on the dedicated QueryFlow QA fixture."""

import argparse
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

import pyodbc  # type: ignore[import-not-found]

DSN = (
    "Driver={ODBC Driver 18 for SQL Server};Server=tcp:127.0.0.1,14330;"
    "Database=QueryFlowTest;Trusted_Connection=yes;Encrypt=yes;"
    "TrustServerCertificate=no;ConnectRetryCount=0"
)
POLICY_COUNT = """
SELECT COUNT(*) FROM sys.security_predicates p JOIN sys.security_policies s
 ON p.object_id=s.object_id
WHERE p.target_object_id=OBJECT_ID('qf_fixture.sample') AND s.is_enabled=1
"""


@contextmanager
def qa_session() -> Iterator[pyodbc.Connection]:
    db = pyodbc.connect(DSN, timeout=5, autocommit=True)
    db.timeout = 6
    try:
        row = db.execute("""
            SELECT CONVERT(sysname, SERVERPROPERTY('InstanceName')), DB_NAME(),
                   CONVERT(int, CONNECTIONPROPERTY('local_tcp_port'))
        """).fetchone()
        if row is None or tuple(row) != ("QUERYFLOW_QA", "QueryFlowTest", 14330):
            raise RuntimeError("Unexpected QA target")
        yield db
    finally:
        db.close()


def value(db: pyodbc.Connection, sql: str) -> object:
    cursor = db.execute(sql)
    try:
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Expected a QA metadata row")
        return row[0]
    finally:
        cursor.close()


def error_codes(error: pyodbc.Error) -> tuple[str, tuple[str, ...]]:
    return str(error.args[0]), tuple(re.findall(r"\((\d{3,5})\)", str(error.args[1])))


def verify_mode() -> None:
    with qa_session() as administrator:
        if value(administrator, "SELECT IS_SRVROLEMEMBER('sysadmin')") != 1:
            raise RuntimeError("Administrative access is required for QA mode checks")
        if (
            value(administrator, "SELECT DATABASEPROPERTYEX(DB_NAME(),'Updateability')")
            != "READ_WRITE"
        ):
            raise RuntimeError("This scenario expects the original READ_WRITE fixture")
        if (
            value(
                administrator,
                """
            SELECT COUNT(*) FROM sys.dm_exec_sessions
            WHERE database_id=DB_ID() AND session_id<>@@SPID AND is_user_process=1
        """,
            )
            != 0
        ):
            raise RuntimeError(
                "Close other QueryFlowTest sessions before running this test"
            )

        administrator.execute("USE [master]").close()
        administrator.execute(
            "ALTER DATABASE [QueryFlowTest] SET READ_ONLY WITH NO_WAIT"
        ).close()
        try:
            with qa_session() as holding:
                holding.execute("BEGIN TRANSACTION").close()
                try:
                    if value(holding, "SELECT OBJECT_ID('qf_fixture.sample')") is None:
                        raise RuntimeError("The synthetic table is unavailable")
                    try:
                        administrator.execute(
                            "ALTER DATABASE [QueryFlowTest] SET READ_WRITE WITH NO_WAIT"
                        ).close()
                    except pyodbc.Error as error:
                        state, numbers = error_codes(error)
                        if state not in {"HYT00", "HYT01"} and not {
                            "5061",
                            "5070",
                        }.intersection(numbers):
                            raise RuntimeError(
                                f"Unexpected mode switch result {state} {numbers}"
                            ) from None
                        print(
                            f"READ_WRITE blocked with live QA transaction ({state} {numbers})"
                        )
                    else:
                        raise AssertionError("READ_WRITE unexpectedly succeeded")
                    if (
                        value(
                            holding,
                            "SELECT DATABASEPROPERTYEX(DB_NAME(),'Updateability')",
                        )
                        != "READ_ONLY"
                    ):
                        raise AssertionError(
                            "Expected the held session to remain READ_ONLY"
                        )
                    for label, statement in (
                        (
                            "ALTER TABLE",
                            "ALTER TABLE qf_fixture.sample ADD [qf_ro_probe] int NULL",
                        ),
                        (
                            "REVOKE",
                            "REVOKE SELECT ON OBJECT::qf_fixture.sample FROM qf_reader",
                        ),
                    ):
                        with qa_session() as other:
                            other.execute("BEGIN TRANSACTION").close()
                            try:
                                other.execute(statement).close()
                            except pyodbc.Error as error:
                                state, numbers = error_codes(error)
                                if "3906" not in numbers:
                                    raise RuntimeError(
                                        f"Unexpected {label} result {state} {numbers}"
                                    ) from None
                                print(f"{label} rejected by READ_ONLY (3906)")
                            else:
                                raise AssertionError(
                                    f"{label} was accepted under READ_ONLY"
                                )
                            finally:
                                other.execute(
                                    "IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION"
                                ).close()
                finally:
                    holding.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION").close()
        finally:
            if (
                value(
                    administrator,
                    """
                SELECT DATABASEPROPERTYEX(N'QueryFlowTest','Updateability')
            """,
                )
                == "READ_ONLY"
            ):
                administrator.execute(
                    "ALTER DATABASE [QueryFlowTest] SET READ_WRITE WITH NO_WAIT"
                ).close()
            if (
                value(
                    administrator,
                    """
                SELECT DATABASEPROPERTYEX(N'QueryFlowTest','Updateability')
            """,
                )
                != "READ_WRITE"
            ):
                raise RuntimeError(
                    "Restore the synthetic QueryFlowTest to its original READ_WRITE mode"
                )
            print("Original QueryFlowTest mode restored")


def visible_policies(db: pyodbc.Connection, actor: str) -> object:
    if actor not in {"qf_reader", "qf_safety_user"}:
        raise ValueError("Unexpected QA database user")
    db.execute(f"EXECUTE AS USER = '{actor}'").close()
    try:
        if (
            value(
                db,
                """
            SELECT HAS_PERMS_BY_NAME('qf_fixture.sample','OBJECT','SELECT')
        """,
            )
            != 1
        ):
            raise RuntimeError("The test actor lacks SELECT on the synthetic table")
        return value(db, POLICY_COUNT)
    finally:
        db.execute("REVERT").close()


def verify_visibility() -> None:
    with qa_session() as administrator:
        administrator.execute("BEGIN TRANSACTION").close()
        try:
            administrator.execute("""
                CREATE FUNCTION qf_fixture_moved.qf_safety_predicate(@id int)
                RETURNS TABLE WITH SCHEMABINDING
                AS RETURN SELECT 1 AS allowed WHERE @id IS NOT NULL
            """).close()
            administrator.execute("""
                CREATE SECURITY POLICY qf_fixture_moved.qf_safety_policy
                  ADD FILTER PREDICATE qf_fixture_moved.qf_safety_predicate(id)
                  ON qf_fixture.sample WITH (STATE = ON)
            """).close()
            if value(administrator, POLICY_COUNT) != 1:
                raise RuntimeError("Expected exactly one synthetic RLS policy")
            if visible_policies(administrator, "qf_reader") != 1:
                raise RuntimeError(
                    "The QA reader cannot see the cross-schema predicate"
                )
            print(
                "Existing reader sees the table and the active cross-schema RLS predicate."
            )

            administrator.execute("CREATE USER qf_safety_user WITHOUT LOGIN").close()
            administrator.execute(
                "GRANT SELECT ON OBJECT::qf_fixture.sample TO qf_safety_user"
            ).close()
            for permission, expected in (
                (None, 0),
                ("VIEW SECURITY DEFINITION", 0),
                ("VIEW DEFINITION", 1),
            ):
                if permission is not None:
                    administrator.execute(
                        f"GRANT {permission} TO qf_safety_user"
                    ).close()
                if visible_policies(administrator, "qf_safety_user") != expected:
                    raise RuntimeError(
                        f"Unexpected policy visibility with {permission or 'SELECT only'}"
                    )
                print(f"{permission or 'SELECT only'} sees {expected} policy entries")
        finally:
            administrator.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION").close()
        if (
            value(
                administrator,
                """
            SELECT COUNT(*) FROM sys.objects
            WHERE name IN (N'qf_safety_predicate', N'qf_safety_policy')
        """,
            )
            != 0
            or value(administrator, "SELECT USER_ID(N'qf_safety_user')") is not None
        ):
            raise RuntimeError("The test objects did not roll back")
        print("Temporary SQL objects and permissions rolled back")


def prepare_reader(pin_file: Path) -> None:
    """Leave just this verified fixture read-only for a separate desktop session."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.connectors.domain import Deadline
    from app.connectors.server_metadata import SQLSERVER_METADATA, Rows, read_metadata
    from app.connectors.sqlserver_policy import inventory

    with qa_session() as db:
        if (
            value(db, "SELECT IS_SRVROLEMEMBER('sysadmin')") != 1
            or value(
                db,
                """
            SELECT COUNT(*) FROM sys.dm_exec_sessions WHERE database_id=DB_ID()
            AND session_id<>@@SPID AND is_user_process=1
        """,
            )
            != 0
            or value(db, "SELECT DATABASEPROPERTYEX(DB_NAME(),'Updateability')")
            != "READ_WRITE"
        ):
            raise RuntimeError("Expected idle read-write fixture and QA administrator")
        db.execute("USE [master]").close()
        db.execute("ALTER DATABASE [QueryFlowTest] SET READ_ONLY WITH NO_WAIT").close()
        try:
            with qa_session() as held:
                held.execute("BEGIN TRANSACTION").close()
                try:
                    if (
                        value(
                            held,
                            """
                        SELECT COUNT(*) FROM sys.database_principals
                        WHERE name='qf_reader' AND type='U'
                        AND SUSER_SNAME(sid)=CONVERT(sysname,SERVERPROPERTY('MachineName'))+N'\\QueryFlowQaReader'
                        AND NOT EXISTS (SELECT 1 FROM sys.plan_guides)
                        AND NOT EXISTS (SELECT 1 FROM sys.sql_expression_dependencies
                           WHERE referenced_id IS NULL OR referenced_id<>referencing_id
                           OR referenced_server_name IS NOT NULL OR referenced_database_name IS NOT NULL
                           OR is_ambiguous=1 OR is_caller_dependent=1)
                        AND NOT EXISTS (SELECT 1 FROM sys.database_permissions
                           WHERE grantee_principal_id=USER_ID('public') AND class=1 AND major_id>0)
                    """,
                        )
                        != 1
                    ):
                        raise RuntimeError(
                            "Unexpected reader, permissions or dependencies"
                        )

                    def read(sql: str, args: tuple[object, ...]) -> Rows:
                        cursor = held.execute(sql, *args)
                        try:
                            return list(cursor.fetchall())
                        finally:
                            cursor.close()

                    def capture() -> str | None:
                        metadata = read_metadata(
                            read,
                            SQLSERVER_METADATA,
                            "QueryFlowTest",
                            "qf_fixture",
                            Deadline(monotonic() + 10, lambda: False),
                        )
                        return inventory(read, metadata, "qf_reader")

                    pin = capture()
                    held.execute("EXECUTE AS USER = 'qf_reader'").close()
                    try:
                        if not pin or capture() != pin:
                            raise RuntimeError("Reader and DBA inventories differ")
                    finally:
                        held.execute("REVERT").close()
                finally:
                    held.execute("IF @@TRANCOUNT>0 ROLLBACK TRANSACTION").close()
            with pin_file.open("x", encoding="ascii") as output:
                output.write(pin)
        except BaseException:
            db.execute(
                "ALTER DATABASE [QueryFlowTest] SET READ_WRITE WITH NO_WAIT"
            ).close()
            raise
        print("QueryFlowTest READ_ONLY, full DBA and reader inventories match")


if __name__ == "__main__":
    pyodbc.pooling = False
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-reader", type=Path)
    args = parser.parse_args()
    if args.prepare_reader:
        prepare_reader(args.prepare_reader)
    else:
        verify_mode()
        verify_visibility()

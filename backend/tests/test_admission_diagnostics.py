"""Operator-facing failures reveal a stage and optional closed probe code only."""

import sys
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from test_sqlserver_admission import TARGET

from administration import inspection, publisher, reader, registry
from administration.diagnostics import Diagnostic, Stage, safe_code
from app.connectors.domain import ProbeCode, ProbeFailure
from app.connectors.sqlserver import SqlServerConnector
from app.query_execution.admission_contracts import AdmissionDenied


@pytest.mark.parametrize(
    "args,expected",
    [
        ([], "arguments"),
        (["inspect"], "arguments"),
        (["inspect", "ABCDEF0123456789"], "arguments.challenge"),
        (["inspect", "0123456789abcdef "], "arguments.challenge"),
        (["inspect", "0123456789abcdef", "extra"], "arguments"),
        (["inspect", "0123456789abcdef"], "session.account"),
    ],
)
def test_argument_and_session_boundaries(
    args: list[str], expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    inspect = Mock()
    monkeypatch.setattr(reader, "inspect", inspect)
    monkeypatch.setattr(
        reader, "verify_session", Mock(side_effect=OSError("sensitive name"))
    )
    with pytest.raises(Diagnostic) as exc:
        reader.main(args)
    assert safe_code(exc.value) == expected
    inspect.assert_not_called()


def test_inspect_ignores_registry_and_prints_exact_receipt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(reader, "verify_session", lambda: None)
    monkeypatch.setattr(reader, "inspect", Mock(return_value=TARGET))
    policy = Mock(side_effect=PermissionError())
    monkeypatch.setattr(reader, "read_trusted", policy)
    code = "0123456789abcdef"
    reader.main(["inspect", code])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and lines[-1] == inspection.receipt(TARGET, code)
    policy.assert_not_called()


@pytest.mark.parametrize(
    "failure,expected",
    [
        (ProbeFailure(ProbeCode.TLS_ERROR), "connection.tls_error"),
        (ProbeFailure(ProbeCode.AUTH_FAILED), "connection.auth_failed"),
        (ProbeFailure(ProbeCode.DRIVER_MISSING), "connection.driver_missing"),
        (ProbeFailure(ProbeCode.TIMEOUT), "connection.timeout"),
        (RuntimeError("secret ODBC string"), "connection"),
    ],
)
def test_connection_error_classification(
    failure: Exception, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SqlServerConnector, "_connection", Mock(side_effect=failure))
    with pytest.raises(Diagnostic) as exc:
        inspection.inspect(inspection.QA, admin=False)
    assert safe_code(exc.value) == expected
    assert safe_code(failure) == "internal"


@pytest.mark.parametrize(
    "case",
    [
        "metadata.catalog",
        "metadata.inventory",
        "metadata.effective_permissions",
        "session.sid_mismatch",
        "session.token",
    ],
)
def test_inspection_stages(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Mock()
    endpoint = ("QUERYFLOW_QA", "QueryFlowTest", 14330, 0, "READ_ONLY")
    read = Mock(side_effect=[[endpoint], []])
    monkeypatch.setattr(
        SqlServerConnector,
        "_connection",
        Mock(return_value=nullcontext((db, Mock()))),
    )
    monkeypatch.setattr(SqlServerConnector, "reader", Mock(return_value=read))
    monkeypatch.setattr(
        inspection,
        "read_metadata",
        Mock(return_value=Mock(partial=case == "metadata.catalog")),
    )
    if case != "metadata.effective_permissions":
        result = TARGET.model_copy(
            update={"database_user": inspection.QA.user, "table": inspection.QA.table}
        )
        monkeypatch.setattr(
            inspection,
            "binding",
            Mock(
                return_value=result,
                side_effect=AdmissionDenied if case == "metadata.inventory" else None,
            ),
        )
    monkeypatch.setattr(
        inspection,
        "process_sid",
        Mock(
            return_value="other",
            side_effect=OSError if case == "session.token" else None,
        ),
    )
    with pytest.raises(Diagnostic) as exc:
        inspection.inspect(inspection.QA, admin=False)
    assert safe_code(exc.value) == case
    db.cursor.return_value.execute.assert_called_with("ROLLBACK TRANSACTION")


def test_access_denial_does_not_read_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "verify_session", lambda: None)
    monkeypatch.setattr(
        reader, "verify_read_only", Mock(side_effect=PermissionError("private path"))
    )
    inspect = Mock()
    monkeypatch.setattr(reader, "inspect", inspect)
    with pytest.raises(Diagnostic) as exc:
        reader.main(["active"])
    assert safe_code(exc.value) == "publication.access"
    inspect.assert_not_called()


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, EOFError])
def test_interrupted_install_never_opens_journal(
    monkeypatch: pytest.MonkeyPatch, interrupt: type[BaseException]
) -> None:
    monkeypatch.setattr(sys, "argv", ["publisher", "install"])
    monkeypatch.setattr(registry, "require_elevated", lambda: None)
    monkeypatch.setattr(registry, "require_empty", lambda: None)
    monkeypatch.setattr("pathlib.Path.exists", lambda self: False)
    monkeypatch.setattr(publisher, "inspect", Mock(return_value=TARGET))
    monkeypatch.setattr("builtins.input", Mock(side_effect=interrupt))
    journal, replace = Mock(), Mock()
    monkeypatch.setattr(publisher, "journal", journal)
    monkeypatch.setattr(registry, "replace", replace)
    with pytest.raises(SystemExit, match="CANCELLED receipt input"):
        publisher.cli()
    journal.assert_not_called()
    replace.assert_not_called()


@pytest.mark.parametrize("ticks,calls", [([0, 900], 1), ([0, 899, 900], 2)])
def test_receipt_deadline_bounds_both_inspections(
    ticks: list[int], calls: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    nonce = "0102030405060708"
    inspect = Mock(return_value=TARGET)
    monkeypatch.setattr(publisher, "inspect", inspect)
    monkeypatch.setattr("secrets.token_hex", lambda n: nonce)
    monkeypatch.setattr("builtins.input", lambda _: inspection.receipt(TARGET, nonce))
    monkeypatch.setattr(publisher, "monotonic", Mock(side_effect=ticks))
    with pytest.raises(Diagnostic) as exc:
        publisher.approved(True)
    assert exc.value.step is Stage.EXPIRED and inspect.call_count == calls

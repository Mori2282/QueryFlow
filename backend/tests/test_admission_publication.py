"""Operator workflow tests. Never provision registry keys or open a database."""

import ctypes as c
import sys
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_sqlserver_admission import ISSUED, SID, TARGET

from administration import publisher as pub
from administration import registry
from administration.inspection import receipt
from app.query_execution import windows_admission as native
from app.query_execution.admission_contracts import (
    ActiveAdmission,
    AdmissionDenied,
    Revocation,
    parse_document,
)


def test_publish_replace_revoke_and_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Mock()
    monkeypatch.setattr(registry, "replace", store)
    path = tmp_path / "operator.jsonl"
    initial = pub.issue(TARGET, None, ISSUED)
    newer = pub.issue(TARGET, initial, ISSUED, 168)
    retired = pub.revoke(newer, ISSUED)
    fresh = pub.issue(TARGET, retired, ISSUED)
    old_id = None
    for i, (before, after) in enumerate(
        ((None, initial), (initial, newer), (newer, retired), (retired, fresh)), 1
    ):
        with path.open("x+b" if before is None else "r+b") as log:
            pub.publish(log, SID, before, after)
            store.assert_called_with(SID, before, after)
            pub.check_log(log, after)
            with pytest.raises(AdmissionDenied):
                pub.check_log(log, before)
        current = parse_document(after)
        assert current.generation == i
        if isinstance(current, Revocation):
            assert current.publication_id == old_id
        else:
            assert current.publication_id != old_id
            assert current.expires_at == ISSUED + timedelta(days=7 if i == 2 else 1)
        old_id = current.publication_id
    assert store.call_count == 4
    for secret in (SID, TARGET.inventory_sha256, TARGET.database, TARGET.host):
        assert secret not in path.read_text()


def test_interrupted_publication_never_replays_previous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Mock(side_effect=[None, OSError()])
    monkeypatch.setattr(registry, "replace", store)
    first = pub.issue(TARGET, None, ISSUED)
    retired = pub.revoke(first, ISSUED)
    with (tmp_path / "journal").open("x+b") as log:
        pub.publish(log, SID, None, first)
        with pytest.raises(OSError):
            pub.publish(log, SID, first, retired)
        for previous in (None, first):
            with pytest.raises(AdmissionDenied):
                pub.publish(log, SID, previous, pub.issue(TARGET, previous, ISSUED))
        assert store.call_count == 2


def test_reject_cross_reader_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Mock()
    monkeypatch.setattr(registry, "replace", store)
    first = pub.issue(TARGET, None, ISSUED)
    retired = pub.revoke(first, ISSUED)
    with (tmp_path / "journal").open("x+b") as log:
        with pytest.raises(AdmissionDenied):
            pub.publish(log, SID + "1", None, first)
        with pytest.raises(AdmissionDenied):
            pub.publish(log, SID, None, retired)
        pub.publish(log, SID, None, first)
        pub.publish(log, SID, first, retired)
        for prior in (first, retired):
            with pytest.raises(AdmissionDenied):
                pub.publish(log, SID, prior, first)
        assert store.call_count == 2
        with pytest.raises(AdmissionDenied):
            pub.check_log(log, retired + b" ")


@pytest.mark.parametrize("hours", [-1, 0, 169, True])
def test_bad_hours(hours: int) -> None:
    with pytest.raises(AdmissionDenied):
        pub.issue(TARGET, None, ISSUED, hours)


@pytest.mark.parametrize("case", ["ok", "changed", "stale", "wrong", "other"])
def test_handshake(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    nonce = "0102030405060708"
    changed = TARGET.model_copy(update={"port": 1234})
    monkeypatch.setattr("secrets.token_hex", lambda n: nonce)
    monkeypatch.setattr(
        pub,
        "inspect",
        Mock(side_effect=[TARGET, changed if case == "changed" else TARGET]),
    )
    monkeypatch.setattr(
        pub, "monotonic", Mock(side_effect=[20, 920 if case == "stale" else 21, 21])
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda _: receipt(
            changed if case == "other" else TARGET,
            nonce if case != "wrong" else "00" * 8,
        ),
    )
    if case == "ok":
        assert pub.approved(True) == (TARGET, None)
    else:
        with pytest.raises(AdmissionDenied):
            pub.approved(True)


def test_refuse_acl_injection() -> None:
    with pytest.raises(ValueError):
        native.template(SID + ")(A;;KA;;;WD")


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 descriptor and token APIs")
def test_windows_template_in_memory() -> None:
    assert native.process_sid().startswith("S-1-")
    with registry.security(SID) as attributes:
        sd = c.c_void_p(attributes.descriptor)
        assert native.descriptor_text(sd) == native.template(SID)
        present, defaulted, acl = c.c_int(), c.c_int(), c.c_void_p()
        api = c.windll.advapi32
        assert api.GetSecurityDescriptorDacl(
            sd, c.byref(present), c.byref(acl), c.byref(defaulted)
        )
        assert present.value and not defaulted.value and acl.value
        masks = []
        for i in range(3):
            ace = c.c_void_p()
            assert api.GetAce(acl, i, c.byref(ace)) and ace.value
            assert (
                c.c_ushort.from_address(ace.value).value == 0
            )  # ALLOW, no inheritance
            masks.append(c.c_ulong.from_address(ace.value + 4).value)
        assert masks == [0xF003F, 0xF003F, 0x20001]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows byte range lock")
def test_persistent_operator_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(registry, "replace", Mock())
    first = pub.issue(TARGET, None, ISSUED)
    with pub.journal(True) as log:
        pub.publish(log, SID, None, first)
        with pytest.raises(OSError), pub.journal(False):
            pytest.fail("overlapping writer")
    with pub.journal(False) as log:
        pub.check_log(log, first)
    with pytest.raises(FileExistsError), pub.journal(True):
        pytest.fail("overwrote the journal")


def test_registry_read_has_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    active = pub.issue(TARGET, None, ISSUED)
    assert isinstance(parse_document(active), ActiveAdmission)
    monkeypatch.setattr(native, "process_sid", lambda: SID)
    reader = Mock(
        side_effect=[active, PermissionError(), FileNotFoundError(), OSError()]
    )
    monkeypatch.setattr(native, "read_policy", reader)
    assert native.read_trusted() == active
    for _ in range(3):
        with pytest.raises(AdmissionDenied):
            native.read_trusted()
    assert reader.call_count == 4


@pytest.mark.skipif(sys.platform != "win32", reason="Windows handle boundary")
@pytest.mark.parametrize(
    "case", ["ok", "other_path", "acl", "extra_value", "changed", "bytes"]
)
def test_verified_read_on_same_handles(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import winreg

    raw = pub.issue(TARGET, None, ISSUED)
    parent, key = 123, 456
    monkeypatch.setattr(winreg, "OpenKey", Mock(return_value=nullcontext(789)))
    monkeypatch.setattr(
        native, "open_child", Mock(side_effect=[nullcontext(parent), nullcontext(key)])
    )
    monkeypatch.setattr(
        winreg,
        "QueryInfoKey",
        Mock(
            side_effect=[
                (1, 0, 9),
                (0, 2 if case == "extra_value" else 1, 9),
                (0, 1, 10 if case == "changed" else 9),
            ]
        ),
    )
    data = Mock(side_effect=[raw, raw + b" " if case == "bytes" else raw])
    monkeypatch.setattr(native, "query_bytes", data)

    def check(handle: int, path: str, sid: str) -> None:
        assert sid == SID
        if handle == parent:
            assert path == native.NATIVE_PATH
            if case == "other_path":
                raise AdmissionDenied
        else:
            assert handle == key and path == native.NATIVE_PATH + "\\" + native.SECTION
            if case == "acl":
                raise AdmissionDenied

    monkeypatch.setattr(native, "verify_key", check)
    if case == "ok":
        assert native.read_policy(SID) == raw
        assert data.call_count == 2
        data.assert_called_with(key)
    else:
        with pytest.raises(AdmissionDenied):
            native.read_policy(SID)
        if case in {"other_path", "acl", "extra_value"}:
            data.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows handle boundary")
def test_install_refuses_existing_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    import winreg

    monkeypatch.setattr(registry, "require_elevated", lambda: None)
    monkeypatch.setattr(winreg, "OpenKey", Mock(return_value=nullcontext(1)))
    monkeypatch.setattr(registry, "open_child", Mock(return_value=nullcontext(2)))
    with pytest.raises(AdmissionDenied):
        registry.require_empty()

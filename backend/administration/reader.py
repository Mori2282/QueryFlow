"""Standalone, unprivileged operator check. Does not ship in QueryFlow."""

import ctypes
import re
import sys
from hashlib import sha256

from administration.diagnostics import Diagnostic, Stage, safe_code, stage
from administration.inspection import QA, inspect, receipt
from app.query_execution.admission import AdmissionSession, PublicationRef
from app.query_execution.admission_contracts import (
    ActiveAdmission,
    AdmissionDenied,
    Revocation,
    parse_document,
)
from app.query_execution.windows_admission import (
    PRODUCT,
    SECTION,
    open_child,
    process_sid,
    read_trusted,
)

if sys.platform == "win32":
    import winreg


def verify_read_only() -> None:
    with (
        winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            "SOFTWARE",
            0,
            winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY,
        ) as root,
        open_child(int(root), PRODUCT) as product,
    ):
        for parent, name in ((int(root), PRODUCT), (product, SECTION)):
            for right in (
                winreg.KEY_SET_VALUE,
                winreg.KEY_CREATE_SUB_KEY,
                winreg.KEY_CREATE_LINK,
                0x10000,
                0x40000,
                0x80000,  # DELETE, WRITE_DAC, WRITE_OWNER
            ):
                try:
                    with open_child(parent, name, right):
                        raise Diagnostic(Stage.WRITE)
                except PermissionError as exc:
                    if exc.winerror != 5:
                        raise AdmissionDenied from None


def verify_session() -> None:
    if sys.platform != "win32":
        raise AdmissionDenied
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise Diagnostic(Stage.ELEVATED)
    name = ctypes.create_unicode_buffer(257)
    length = ctypes.c_ulong(len(name))
    if (
        not ctypes.windll.advapi32.GetUserNameW(name, ctypes.byref(length))
        or name.value != QA.local_account
    ):
        raise AdmissionDenied


def active_reference() -> PublicationRef:
    with stage(Stage.READ):
        raw = read_trusted()
    with stage(Stage.FORMAT):
        doc = parse_document(raw)
    if not isinstance(doc, ActiveAdmission):
        raise Diagnostic(Stage.STATE)
    return PublicationRef(doc.publication_id, doc.generation, sha256(raw).hexdigest())


def main(args: list[str]) -> None:
    if args[:1] == ["inspect"]:
        if len(args) != 2:
            raise Diagnostic(Stage.ARGUMENTS)
        if not re.fullmatch("[0-9a-f]{16}", args[1]):
            raise Diagnostic(Stage.CHALLENGE)
    elif args not in (["active"], ["revoked"]):
        raise Diagnostic(Stage.ARGUMENTS)
    with stage(Stage.SESSION):
        verify_session()
    if args[0] == "inspect":
        observed = inspect(QA, admin=False)
        with stage(Stage.RECEIPT):
            answer = receipt(observed, args[1])
        print("PASS reader inventory. Compare in the trusted DBA console:")
        print(answer)
        return
    with stage(Stage.ACL):
        verify_read_only()
    if args == ["revoked"]:
        with stage(Stage.READ):
            raw = read_trusted()
        with stage(Stage.FORMAT):
            doc = parse_document(raw)
        if not isinstance(doc, Revocation):
            raise Diagnostic(Stage.STATE)
        print("PASS write denied, revoked generation", doc.generation)
        return
    observed = inspect(QA, admin=False)
    with stage(Stage.TOKEN):
        sid = process_sid()
    # AdmissionSession deliberately hides source errors. Keep diagnostics
    # local to this operator tool while re-reading the policy on every check.
    expected = active_reference()
    with stage(Stage.VALIDITY):
        window = AdmissionSession(read_trusted).check(
            QA.profile(), sid, observed, expected=expected
        )
    print("PASS write denied, current active generation", window.reference.generation)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit("CANCELLED reader")
    except Exception as error:
        sys.exit("DENIED " + safe_code(error))

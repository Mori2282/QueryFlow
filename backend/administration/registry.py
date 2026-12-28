"""Operator-only registry writes. The normal application has no writer import."""

import ctypes as c
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import byref, c_ulong, c_void_p

from app.query_execution.admission_contracts import AdmissionDenied
from app.query_execution.windows_admission import (
    NATIVE_PATH,
    PRODUCT,
    SECTION,
    VALUE,
    open_child,
    query_bytes,
    read_policy,
    template,
    verify_key,
)

if sys.platform == "win32":
    import winreg


class SecurityAttributes(c.Structure):
    _fields_ = [("length", c_ulong), ("descriptor", c_void_p), ("inherit", c.c_int)]


@contextmanager
def security(sid: str) -> Iterator[SecurityAttributes]:
    data = c_void_p()
    if not c.windll.advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        template(sid), 1, byref(data), None
    ):
        raise AdmissionDenied
    try:
        yield SecurityAttributes(c.sizeof(SecurityAttributes), data, 0)
    finally:
        c.windll.kernel32.LocalFree(data)


@contextmanager
def _create(parent: int, name: str, sid: str) -> Iterator[int]:
    key = c_void_p()
    disposition = c_ulong()
    with security(sid) as attributes:
        status = c.windll.advapi32.RegCreateKeyExW(
            c_void_p(parent),
            name,
            0,
            None,
            0,
            winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY,
            byref(attributes),
            byref(key),
            byref(disposition),
        )
    if status or not key.value:
        raise c.WinError(status)
    try:
        if disposition.value != 1:  # REG_CREATED_NEW_KEY only
            raise AdmissionDenied
        yield key.value
    finally:
        winreg.CloseKey(key.value)


def require_elevated() -> None:
    if (
        sys.platform != "win32"
        or c.sizeof(c_void_p) != 8
        or not c.windll.shell32.IsUserAnAdmin()
    ):
        raise AdmissionDenied


def require_empty() -> None:
    require_elevated()
    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        "SOFTWARE",
        0,
        winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
    ) as root:
        try:
            with open_child(int(root), PRODUCT):
                raise AdmissionDenied
        except FileNotFoundError as e:
            if e.winerror != 2:
                raise AdmissionDenied from None


def current() -> bytes:
    """Revocation must remain possible without a working server or reader login."""
    from app.query_execution.admission_contracts import ActiveAdmission, parse_document

    require_elevated()
    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\QueryFlow\SqlServerExecution",
        0,
        winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
    ) as key:
        raw = query_bytes(int(key))
    doc = parse_document(raw)
    if not isinstance(doc, ActiveAdmission) or raw != read_policy(doc.reader_sid):
        raise AdmissionDenied
    return raw


def replace(sid: str, previous: bytes | None, document: bytes) -> None:
    require_elevated()
    if previous is None:
        require_empty()
    elif read_policy(sid) != previous:
        raise AdmissionDenied
    rights = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    if previous is None:
        rights |= winreg.KEY_CREATE_SUB_KEY
    with (
        winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE", 0, rights) as root,
        (
            _create(int(root), PRODUCT, sid)
            if previous is None
            else open_child(int(root), PRODUCT)
        ) as parent,
    ):
        verify_key(parent, NATIVE_PATH, sid)
        with (
            _create(parent, SECTION, sid)
            if previous is None
            else open_child(parent, SECTION, winreg.KEY_ALL_ACCESS)
        ) as key:
            verify_key(key, NATIVE_PATH + "\\" + SECTION, sid)
            if previous is None:
                if winreg.QueryInfoKey(key)[:2] != (0, 0):
                    raise AdmissionDenied
            elif query_bytes(key) != previous:
                raise AdmissionDenied
            # One complete REG_BINARY replacement. No delete or restore on error.
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_BINARY, document)
            winreg.FlushKey(key)
    if read_policy(sid) != document:
        raise AdmissionDenied

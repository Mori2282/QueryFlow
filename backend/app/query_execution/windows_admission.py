"""Read-only, native 64-bit machine policy. No caller-supplied paths or fallback."""

import ctypes as c
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import byref, c_ulong, c_void_p, c_wchar_p

from app.query_execution.admission_contracts import (
    MAX_DOCUMENT_BYTES,
    AdmissionDenied,
    InventoryBinding,
)

if sys.platform == "win32":
    import winreg

PRODUCT = "QueryFlow"
SECTION = "SqlServerExecution"
VALUE = "Admission"
READ = 0x20001  # READ_CONTROL | KEY_QUERY_VALUE
OWNER_DACL = 5
NATIVE_PATH = "\\REGISTRY\\MACHINE\\SOFTWARE\\QueryFlow"


def process_sid() -> str:
    """TokenUser of this process, independent of names and environment."""
    if sys.platform != "win32" or c.sizeof(c_void_p) != 8:
        raise AdmissionDenied
    api = c.windll.advapi32
    token = c_void_p()
    if not api.OpenProcessToken(c_void_p(-1), 8, byref(token)):  # TOKEN_QUERY
        raise AdmissionDenied
    try:
        data = c.create_string_buffer(256)
        size = c_ulong()
        if not api.GetTokenInformation(token, 1, data, len(data), byref(size)):
            raise AdmissionDenied
        text = c_wchar_p()
        if not api.ConvertSidToStringSidW(c_void_p.from_buffer(data), byref(text)):
            raise AdmissionDenied
        try:
            if not text.value:
                raise AdmissionDenied
            return text.value
        finally:
            c.windll.kernel32.LocalFree(text)
    finally:
        c.windll.kernel32.CloseHandle(token)


def descriptor_text(descriptor: object) -> str:
    text = c_wchar_p()
    api = c.windll.advapi32
    if not api.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, 1, OWNER_DACL, byref(text), None
    ):
        raise AdmissionDenied
    try:
        if not text.value:
            raise AdmissionDenied
        return text.value
    finally:
        c.windll.kernel32.LocalFree(text)


def template(sid: str) -> str:
    # Non-inheriting, explicitly protected on BOTH product and policy keys.
    InventoryBinding.account_sid(sid)
    # Windows renders 0x20001 as CC (bit 1) + RC (READ_CONTROL) in SDDL.
    return f"O:BAD:P(A;;KA;;;SY)(A;;KA;;;BA)(A;;CCRC;;;{sid})"


def verify_key(key: int, path: str, sid: str) -> None:
    handle = c_void_p(key)
    name = c.create_string_buffer(1024)
    size = c_ulong()
    # KeyNameInformation. Reject virtualization, redirected handles and links.
    if c.windll.ntdll.NtQueryKey(handle, 3, name, len(name), byref(size)):
        raise AdmissionDenied
    length = c_ulong.from_buffer(name).value
    if (
        length + 4 != size.value
        or size.value > len(name)
        or name.raw[4 : size.value].decode("utf-16-le").upper() != path.upper()
    ):
        raise AdmissionDenied
    sd = c.create_string_buffer(4096)
    size.value = len(sd)
    if c.windll.advapi32.RegGetKeySecurity(handle, OWNER_DACL, sd, byref(size)):
        raise AdmissionDenied
    if descriptor_text(sd) != template(sid):
        raise AdmissionDenied


@contextmanager
def open_child(parent: int, name: str, access: int = READ) -> Iterator[int]:
    key = c_void_p()
    status = c.windll.advapi32.RegOpenKeyExW(
        c_void_p(parent), name, 8, access | winreg.KEY_WOW64_64KEY, byref(key)
    )  # REG_OPTION_OPEN_LINK instead of following symbolic links
    if status or not key.value:
        raise c.WinError(status)
    try:
        yield key.value
    finally:
        winreg.CloseKey(key.value)


def query_bytes(key: int) -> bytes:
    data = c.create_string_buffer(MAX_DOCUMENT_BYTES)
    size = c_ulong(len(data))
    kind = c_ulong()
    status = c.windll.advapi32.RegQueryValueExW(
        c_void_p(key), VALUE, None, byref(kind), data, byref(size)
    )
    if status or kind.value != winreg.REG_BINARY or not 0 < size.value <= len(data):
        raise AdmissionDenied
    return data.raw[: size.value]


def read_policy(sid: str) -> bytes:
    """The supplied SID is used for ACL comparison only. Windows enforces access."""
    if sys.platform != "win32" or c.sizeof(c_void_p) != 8:
        raise AdmissionDenied
    with (
        winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, "SOFTWARE", 0, READ | winreg.KEY_WOW64_64KEY
        ) as root,
        open_child(int(root), PRODUCT) as parent,
    ):
        verify_key(parent, NATIVE_PATH, sid)
        if winreg.QueryInfoKey(parent)[:2] != (1, 0):
            raise AdmissionDenied
        with open_child(parent, SECTION) as key:
            path = NATIVE_PATH + "\\" + SECTION
            verify_key(key, path, sid)
            before = winreg.QueryInfoKey(key)
            if before[:2] != (0, 1):
                raise AdmissionDenied
            raw = query_bytes(key)
            verify_key(key, path, sid)
            verify_key(parent, NATIVE_PATH, sid)
            if before != winreg.QueryInfoKey(key) or raw != query_bytes(key):
                raise AdmissionDenied
            return raw


def read_trusted() -> bytes:
    try:
        return read_policy(process_sid())
    except Exception:
        raise AdmissionDenied from None

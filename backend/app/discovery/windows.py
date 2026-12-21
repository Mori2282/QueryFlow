"""Read-only Windows inventory primitives."""

import ctypes as c
import os
import socket
import stat
import sys
from collections.abc import Callable, Iterator
from ctypes import wintypes as w
from pathlib import Path
from typing import NamedTuple

from app.discovery.domain import ProviderUnavailable

if sys.platform == "win32":
    import winreg

Checkpoint = Callable[[], None]
LIMIT = 4096
MAX_CONFIG_BYTES = 256 * 1024


class Process(NamedTuple):
    name: str
    pid: int


class Service(NamedTuple):
    name: str
    state: int
    pid: int


class Listener(NamedTuple):
    version: int
    port: int
    pid: int


class ProcessEntry(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("pid", w.DWORD),
        ("heap", c.c_size_t),
        ("module", w.DWORD),
        ("threads", w.DWORD),
        ("parent", w.DWORD),
        ("priority", w.LONG),
        ("flags", w.DWORD),
        ("name", w.WCHAR * 260),
    ]
    name: str
    pid: int


class ServiceStatus(c.Structure):
    _fields_ = [
        (field, w.DWORD)
        for field in (
            "type",
            "state",
            "controls",
            "win32",
            "service",
            "checkpoint",
            "hint",
            "pid",
            "flags",
        )
    ]
    state: int
    pid: int


class ServiceEntry(c.Structure):
    _fields_ = [("name", w.LPWSTR), ("display", w.LPWSTR), ("status", ServiceStatus)]
    name: str
    status: ServiceStatus


class IPv4Row(c.Structure):
    _fields_ = [
        (name, w.DWORD)
        for name in ("state", "local", "port", "remote", "remote_port", "pid")
    ]
    local: int
    port: int
    pid: int


class IPv6Row(c.Structure):
    _fields_ = [
        ("local", c.c_ubyte * 16),
        ("local_scope", w.DWORD),
        ("port", w.DWORD),
        ("remote", c.c_ubyte * 16),
        ("remote_scope", w.DWORD),
        ("remote_port", w.DWORD),
        ("state", w.DWORD),
        ("pid", w.DWORD),
    ]
    local: c.Array[c.c_ubyte]
    port: int
    pid: int


class WindowsInventory:
    def listeners(self, checkpoint: Checkpoint) -> Iterator[Listener]:
        with_table = c.WinDLL("iphlpapi").GetExtendedTcpTable
        with_table.argtypes = [
            c.c_void_p,
            c.POINTER(w.DWORD),
            w.BOOL,
            w.ULONG,
            c.c_int,
            w.ULONG,
        ]
        with_table.restype = w.DWORD
        for family, row_type in ((socket.AF_INET, IPv4Row), (socket.AF_INET6, IPv6Row)):
            size = w.DWORD()
            buffer = None
            for _ in range(3):
                checkpoint()
                status = with_table(
                    buffer, c.byref(size), False, family, 3, 0
                )  # OWNER_PID_LISTENER
                if status != 122:  # ERROR_INSUFFICIENT_BUFFER
                    break
                if size.value > 1024 * 1024:
                    raise ProviderUnavailable
                buffer = c.create_string_buffer(size.value)
            if status == 50 and family == socket.AF_INET6:
                continue  # IPv6 is disabled
            if status or buffer is None:
                raise ProviderUnavailable
            count = w.DWORD.from_buffer(buffer).value
            offset = c.sizeof(w.DWORD)
            if count > (len(buffer) - offset) // c.sizeof(row_type):
                raise ProviderUnavailable
            for row in (row_type * count).from_buffer(buffer, offset):
                checkpoint()
                port = socket.ntohs(row.port & 65535)
                if port == 0:
                    continue
                if isinstance(row, IPv4Row):
                    if row.local in (0, 0x0100007F):
                        yield Listener(4, port, row.pid)
                elif bytes(row.local) in (bytes(16), bytes(15) + b"\x01"):
                    yield Listener(6, port, row.pid)

    def processes(self, checkpoint: Checkpoint) -> Iterator[Process]:
        kernel = c.WinDLL("kernel32", use_last_error=True)
        snapshot = kernel.CreateToolhelp32Snapshot
        snapshot.argtypes, snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
        close = kernel.CloseHandle
        close.argtypes, close.restype = [w.HANDLE], w.BOOL
        first, next_entry = kernel.Process32FirstW, kernel.Process32NextW
        for read in (first, next_entry):
            read.argtypes, read.restype = [w.HANDLE, c.POINTER(ProcessEntry)], w.BOOL
        handle = snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if handle == c.c_void_p(-1).value:
            raise ProviderUnavailable
        try:
            row = ProcessEntry()
            row.size = c.sizeof(row)
            found = first(handle, c.byref(row))
            for _ in range(LIMIT):
                checkpoint()
                if not found:
                    if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                        raise ProviderUnavailable
                    return
                yield Process(row.name.casefold(), row.pid)
                found = next_entry(handle, c.byref(row))
            raise ProviderUnavailable
        finally:
            close(handle)

    def services(self, checkpoint: Checkpoint) -> Iterator[Service]:
        scm = c.WinDLL("advapi32", use_last_error=True)
        open_scm = scm.OpenSCManagerW
        open_scm.argtypes = [w.LPCWSTR, w.LPCWSTR, w.DWORD]
        open_scm.restype = w.HANDLE
        close = scm.CloseServiceHandle
        close.argtypes, close.restype = [w.HANDLE], w.BOOL
        fetch = scm.EnumServicesStatusExW
        fetch.argtypes = [
            w.HANDLE,
            w.DWORD,
            w.DWORD,
            w.DWORD,
            c.c_void_p,
            w.DWORD,
            c.POINTER(w.DWORD),
            c.POINTER(w.DWORD),
            c.POINTER(w.DWORD),
            w.LPCWSTR,
        ]
        fetch.restype = w.BOOL
        handle = open_scm(None, None, 4)  # SC_MANAGER_ENUMERATE_SERVICE
        if not handle:
            raise ProviderUnavailable
        try:
            needed, count, resume = w.DWORD(), w.DWORD(), w.DWORD()
            buffer = c.create_string_buffer(256 * 1024)
            for _ in range(8):
                checkpoint()
                finished = fetch(
                    handle,
                    0,
                    0x30,
                    3,
                    buffer,
                    len(buffer),
                    c.byref(needed),
                    c.byref(count),
                    c.byref(resume),
                    None,
                )
                if not finished and c.get_last_error() != 234:  # ERROR_MORE_DATA
                    raise ProviderUnavailable
                if count.value > len(buffer) // c.sizeof(ServiceEntry):
                    raise ProviderUnavailable
                entries = (ServiceEntry * count.value).from_buffer(buffer)
                for entry in entries:
                    checkpoint()
                    yield Service(entry.name, entry.status.state, entry.status.pid)
                if finished:
                    return
                if not count.value:
                    break
            raise ProviderUnavailable
        finally:
            close(handle)

    def keys(
        self, path: str, checkpoint: Checkpoint, *, current_user: bool = False
    ) -> Iterator[str]:
        root = winreg.HKEY_CURRENT_USER if current_user else winreg.HKEY_LOCAL_MACHINE
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                key = winreg.OpenKey(root, path, access=winreg.KEY_READ | view)
            except FileNotFoundError:
                continue
            with key:
                count = winreg.QueryInfoKey(key)[0]
                for index in range(min(count, LIMIT)):
                    checkpoint()
                    yield winreg.EnumKey(key, index)

    def values(
        self,
        path: str,
        checkpoint: Checkpoint,
        *,
        names: tuple[str, ...] = (),
        current_user: bool = False,
    ) -> Iterator[tuple[str, str, int]]:
        root = winreg.HKEY_CURRENT_USER if current_user else winreg.HKEY_LOCAL_MACHINE
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                key = winreg.OpenKey(root, path, access=winreg.KEY_READ | view)
            except FileNotFoundError:
                continue
            with key:
                if names:
                    for name in names:
                        checkpoint()
                        try:
                            value, kind = winreg.QueryValueEx(key, name)
                        except FileNotFoundError:
                            continue
                        if (
                            kind == winreg.REG_SZ
                            and isinstance(value, str)
                            and len(value) <= 512
                        ):
                            yield name, value, view
                else:
                    count = winreg.QueryInfoKey(key)[1]
                    for index in range(min(count, LIMIT)):
                        checkpoint()
                        name, value, kind = winreg.EnumValue(key, index)
                        if (
                            kind == winreg.REG_SZ
                            and isinstance(value, str)
                            and len(value) <= 512
                        ):
                            yield name, value, view

    def config(self, path: Path) -> str | None:
        if not local_regular_file(path):
            return None
        try:
            with path.open("rb") as file:
                data = file.read(MAX_CONFIG_BYTES + 1)
        except FileNotFoundError:
            return None
        if len(data) > MAX_CONFIG_BYTES:
            raise ProviderUnavailable
        encoding = (
            "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        )
        try:
            return data.decode(encoding)
        except UnicodeError:
            try:
                return data.decode("cp1251")
            except UnicodeError:
                raise ProviderUnavailable from None


def local_regular_file(path: Path) -> bool:
    if sys.platform != "win32" or not path.is_absolute() or len(path.drive) != 2:
        return False
    if ".." in path.parts or any(":" in part for part in path.parts[1:]):
        return False
    drive_type = c.WinDLL("kernel32").GetDriveTypeW
    drive_type.argtypes, drive_type.restype = [w.LPCWSTR], w.UINT
    if drive_type(path.anchor) not in (2, 3):  # removable and fixed local media
        return False
    try:
        for component in (*reversed(path.parents), path):
            info = os.lstat(component)
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
        return stat.S_ISREG(info.st_mode)
    except FileNotFoundError:
        return False

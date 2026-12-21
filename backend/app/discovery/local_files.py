"""Open local Windows files and directories without following reparse points."""

import ctypes as c
import os
import struct
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from ctypes import wintypes as w
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import msvcrt

ATTR_DIRECTORY = 0x10
ATTR_REPARSE = 0x400
DIRECTORY_ROW = struct.Struct("<II6qIII")


class UnsafeLocalPath(OSError):
    pass


def normalized_local_path(path: Path) -> Path:
    if (
        not path.is_absolute()
        or len(path.drive) != 2
        or not path.drive[0].isascii()
        or not path.drive[0].isalpha()
        or len(path.parts) < 2
        or ".." in path.parts
        or any(":" in part or part.endswith((".", " ")) for part in path.parts[1:])
    ):
        raise UnsafeLocalPath
    drive_type = c.WinDLL("kernel32").GetDriveTypeW
    drive_type.argtypes, drive_type.restype = [w.LPCWSTR], w.UINT
    if drive_type(path.anchor) not in (2, 3):
        raise UnsafeLocalPath
    return path


class LocalFiles:
    def __init__(self) -> None:
        kernel = c.WinDLL("kernel32", use_last_error=True)
        self._create = kernel.CreateFileW
        self._create.argtypes = [
            w.LPCWSTR,
            w.DWORD,
            w.DWORD,
            c.c_void_p,
            w.DWORD,
            w.DWORD,
            w.HANDLE,
        ]
        self._create.restype = w.HANDLE
        self._final = kernel.GetFinalPathNameByHandleW
        self._final.argtypes, self._final.restype = (
            [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD],
            w.DWORD,
        )
        self._info = kernel.GetFileInformationByHandleEx
        self._info.argtypes, self._info.restype = (
            [w.HANDLE, c.c_int, c.c_void_p, w.DWORD],
            w.BOOL,
        )
        self._close = kernel.CloseHandle
        self._close.argtypes, self._close.restype = [w.HANDLE], w.BOOL

    def _open(self, path: Path, *, directory: bool) -> int:
        normalized_local_path(path)
        # Reject reparse points in the selected path itself and in all of its ancestors.
        for parent in (*reversed(path.parents), path):
            if parent.lstat().st_file_attributes & ATTR_REPARSE:
                raise UnsafeLocalPath
        access = 1 | 0x80 if directory else 0x80000000  # LIST_DIRECTORY / GENERIC_READ
        flags = (
            0x02000000 | 0x00200000 | 0x00100000
        )  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT | OPEN_NO_RECALL
        handle = self._create(
            str(path), access, 3, None, 3, flags, None
        )  # OPEN_EXISTING, no delete sharing
        if handle == c.c_void_p(-1).value:
            raise OSError(c.get_last_error())
        assert isinstance(handle, int)
        try:
            attributes = (w.DWORD * 2)()
            if not self._info(handle, 9, attributes, c.sizeof(attributes)):
                raise OSError(c.get_last_error())
            if (
                attributes[0] & ATTR_REPARSE
                or bool(attributes[0] & ATTR_DIRECTORY) != directory
            ):
                raise UnsafeLocalPath
            target = c.create_unicode_buffer(32768)
            size = self._final(handle, target, len(target), 0)
            if not 0 < size < len(target):
                raise UnsafeLocalPath
            prefix = chr(92) * 2 + "?" + chr(92)
            final_path = Path(target.value.removeprefix(prefix))
            if final_path != path:
                raise UnsafeLocalPath
        except BaseException:
            self._close(handle)
            raise
        return handle

    @contextmanager
    def open(self, path: Path) -> Iterator[BinaryIO]:
        handle = self._open(path, directory=False)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            self._close(handle)
            raise
        try:
            stream = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            yield stream

    def entries(self, path: Path) -> Generator[tuple[str, bool]]:
        handle = self._open(path, directory=True)
        try:
            buffer = c.create_string_buffer(64 * 1024)
            while self._info(handle, 14, buffer, len(buffer)):  # FileFullDirectoryInfo
                offset = 0
                while True:
                    if offset + DIRECTORY_ROW.size > len(buffer):
                        raise UnsafeLocalPath
                    next_offset, *_, attributes, length, _ea = (
                        DIRECTORY_ROW.unpack_from(buffer, offset)
                    )
                    first = offset + DIRECTORY_ROW.size
                    if length % 2 or first + length > len(buffer):
                        raise UnsafeLocalPath
                    name = c.string_at(c.addressof(buffer) + first, length).decode(
                        "utf-16-le", errors="surrogatepass"
                    )
                    if (
                        name not in (".", "..")
                        and not attributes & ATTR_REPARSE
                        and not any(char in name for char in "\\/:")
                    ):
                        yield name, bool(attributes & ATTR_DIRECTORY)
                    if next_offset == 0:
                        break
                    if next_offset < DIRECTORY_ROW.size + length:
                        raise UnsafeLocalPath
                    offset += next_offset
            if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise OSError(c.get_last_error())
        finally:
            self._close(handle)

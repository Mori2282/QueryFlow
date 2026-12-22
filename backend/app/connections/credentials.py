import ctypes as c
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes as w
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.connections.domain import Revision

GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class CredentialUnavailable(Exception):
    pass


class CredentialNotRequired(Exception):
    pass


class CredentialStorage(StrEnum):
    WINDOWS = "windows"
    SESSION = "session"


class CredentialStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    MISSING = "missing"
    STORED = "stored"
    SESSION = "session"
    UNAVAILABLE = "unavailable"


class ProfileVersion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    revision: Revision


class CredentialInput(ProfileVersion):
    password: SecretStr = Field(min_length=1, max_length=512, repr=False)
    storage: CredentialStorage

    @field_validator("password")
    @classmethod
    def valid_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if "\0" in raw or any(0xD800 <= ord(char) <= 0xDFFF for char in raw):
            raise ValueError("Invalid credential")
        return value


class CredentialState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: CredentialStatus


class CredentialStore(Protocol):
    def contains(self, id: UUID) -> bool: ...

    def read(self, id: UUID) -> SecretStr | None: ...

    def version(self, id: UUID) -> int | None: ...

    def save(self, id: UUID, password: SecretStr) -> None: ...

    def delete(self, id: UUID) -> None: ...


class _Credential(c.Structure):
    _fields_ = [
        ("flags", w.DWORD),
        ("type", w.DWORD),
        ("target", w.LPWSTR),
        ("comment", w.LPWSTR),
        ("last_written", w.FILETIME),
        ("blob_size", w.DWORD),
        ("blob", c.POINTER(c.c_ubyte)),
        ("persist", w.DWORD),
        ("attribute_count", w.DWORD),
        ("attributes", c.c_void_p),
        ("target_alias", w.LPWSTR),
        ("username", w.LPWSTR),
    ]


class WindowsCredentialStore:
    @staticmethod
    def _target(id: UUID) -> str:
        return f"io.github.mori2282.queryflow/profile/{id}"

    @staticmethod
    def _library() -> c.WinDLL:
        if sys.platform != "win32":
            raise CredentialUnavailable
        try:
            return c.WinDLL("Advapi32.dll", use_last_error=True)
        except OSError:
            raise CredentialUnavailable from None

    @contextmanager
    def _entry(self, id: UUID) -> Iterator[_Credential | None]:
        library = self._library()
        read = library.CredReadW
        read.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(c.POINTER(_Credential))]
        read.restype = w.BOOL
        free = library.CredFree
        free.argtypes = [c.c_void_p]
        free.restype = None
        result = c.POINTER(_Credential)()
        if read(self._target(id), GENERIC, 0, c.byref(result)):
            try:
                yield result.contents
            finally:
                if result.contents.blob_size:
                    c.memset(result.contents.blob, 0, result.contents.blob_size)
                free(result)
        elif c.get_last_error() == NOT_FOUND:
            yield None
        else:
            raise CredentialUnavailable

    def contains(self, id: UUID) -> bool:
        with self._entry(id) as entry:
            return entry is not None and int(entry.blob_size) > 0

    def read(self, id: UUID) -> SecretStr | None:
        with self._entry(id) as entry:
            if entry is None or not entry.blob_size:
                return None
            try:
                return SecretStr(
                    c.string_at(entry.blob, entry.blob_size).decode("utf-8")
                )
            except UnicodeError:
                raise CredentialUnavailable from None

    def version(self, id: UUID) -> int | None:
        with self._entry(id) as entry:
            if entry is None:
                return None
            timestamp = entry.last_written
            return (int(timestamp.dwHighDateTime) << 32) | int(timestamp.dwLowDateTime)

    def save(self, id: UUID, password: SecretStr) -> None:
        write = self._library().CredWriteW
        write.argtypes = [c.POINTER(_Credential), w.DWORD]
        write.restype = w.BOOL
        data = bytearray(password.get_secret_value(), "utf-8")
        blob = (c.c_ubyte * len(data)).from_buffer(data)
        entry = _Credential(
            type=GENERIC,
            target=self._target(id),
            blob_size=len(data),
            blob=c.cast(blob, c.POINTER(c.c_ubyte)),
            persist=LOCAL_MACHINE,
            username="QueryFlow",
        )
        try:
            if not write(c.byref(entry), 0):
                raise CredentialUnavailable
        finally:
            c.memset(blob, 0, len(data))

    def delete(self, id: UUID) -> None:
        delete = self._library().CredDeleteW
        delete.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        delete.restype = w.BOOL
        if not delete(self._target(id), GENERIC, 0) and c.get_last_error() != NOT_FOUND:
            raise CredentialUnavailable

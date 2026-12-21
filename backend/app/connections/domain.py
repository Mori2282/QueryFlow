import re
import unicodedata
from enum import StrEnum
from ipaddress import ip_address
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

ProfileName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
Host = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)
]
Revision = Annotated[StrictInt, Field(ge=1)]


class ConnectionKind(StrEnum):
    POSTGRESQL = "postgresql"
    SQL_SERVER = "sql_server"
    SQLITE = "sqlite"


class Authentication(StrEnum):
    PASSWORD = "password"
    INTEGRATED = "integrated"
    NONE = "none"


class TlsVerification(StrEnum):
    FULL = "full"
    CA = "ca"
    NONE = "none"


class ConnectionState(StrEnum):
    UNVERIFIED = "unverified"


def canonical_host(value: str) -> str:
    bracketed = value.startswith("[") and value.endswith("]")
    address = value[1:-1] if bracketed else value
    if "%" not in address:
        try:
            parsed = ip_address(address)
        except ValueError:
            pass
        else:
            if not bracketed or parsed.version == 6:
                return str(parsed)
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", value):
        raise ValueError("Invalid host")
    labels = value.removesuffix(".").split(".")
    if all(label.isdecimal() for label in labels) or not all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
        for label in labels
    ):
        raise ValueError("Invalid host")
    return value.lower()


class ProfileSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ConnectionKind
    name: ProfileName
    timeout_seconds: Annotated[StrictInt, Field(ge=1, le=60)]
    auth: Authentication
    tls: TlsVerification
    host: Host | None = None
    port: Annotated[StrictInt, Field(ge=1, le=65535)] | None = None
    instance: Annotated[Identifier, Field(max_length=63)] | None = None
    database: Identifier | None = None
    username: Identifier | None = None

    @field_validator("name", "instance", "database", "username")
    @classmethod
    def safe_text(cls, value: str | None) -> str | None:
        if value and any(
            unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value
        ):
            raise ValueError("Invalid text")
        return value

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str | None) -> str | None:
        return canonical_host(value) if value is not None else None

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if self.kind is ConnectionKind.SQLITE:
            if (
                self.auth is not Authentication.NONE
                or self.tls is not TlsVerification.NONE
                or any(
                    item is not None
                    for item in (
                        self.host,
                        self.port,
                        self.instance,
                        self.database,
                        self.username,
                    )
                )
            ):
                raise ValueError("SQLite uses a local file")
            return self

        if not self.host or not self.database:
            raise ValueError("Missing server or database")
        if self.auth is Authentication.NONE or (
            self.auth is Authentication.PASSWORD
        ) != (self.username is not None):
            raise ValueError("Invalid authentication parameters")
        if self.kind is ConnectionKind.POSTGRESQL:
            if (
                self.port is None
                or self.instance is not None
                or self.auth is not Authentication.PASSWORD
                or self.tls is TlsVerification.NONE
            ):
                raise ValueError("Invalid PostgreSQL parameters")
        elif (
            self.tls is not TlsVerification.FULL
            or (self.port is None) == (self.instance is None)
            or (
                self.instance is not None
                and not re.fullmatch(r"[\w.$-]{1,63}", self.instance)
            )
        ):
            raise ValueError("Invalid SQL Server parameters")
        return self

    def credential_scope(self) -> tuple[object, ...]:
        return (
            self.kind,
            self.host,
            self.port,
            self.instance,
            self.database,
            self.auth,
            self.username,
            self.tls,
        )


class ProfileInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    settings: ProfileSettings
    file_selection_id: UUID | None = None

    @model_validator(mode="after")
    def file_only_for_sqlite(self) -> Self:
        if (
            self.settings.kind is not ConnectionKind.SQLITE
            and self.file_selection_id is not None
        ):
            raise ValueError("File selection requires SQLite")
        return self


class ProfileUpdate(ProfileInput):
    revision: Revision


class ConnectionProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    revision: Revision
    settings: ProfileSettings
    file_name: str | None
    state: ConnectionState

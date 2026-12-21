from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Port = Annotated[int, Field(strict=True, ge=1, le=65535)]
InstanceName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9 _.\x24-]{0,62}$")]
Version = Annotated[str, Field(pattern=r"^[0-9]{1,6}(\.[0-9]{1,6}){0,4}$")]
Loopback = Literal["127.0.0.1", "::1"]


class DiscoveryMethod(StrEnum):
    PROCESSES = "processes"
    SERVICES = "services"
    REGISTRY = "registry"
    CONFIGURATION = "configuration"
    DRIVERS = "drivers"
    LISTENERS = "listeners"
    FILES = "files"


class SourceType(StrEnum):
    POSTGRESQL = "postgresql"
    SQL_SERVER = "sql_server"
    SSMS = "ssms"
    ONE_C = "one_c"
    UNKNOWN = "unknown"
    SQLITE = "sqlite"
    EXCEL = "excel"
    CSV = "csv"


class ObjectKind(StrEnum):
    INSTANCE = "instance"
    PROCESS = "process"
    CLIENT = "client"
    DRIVER = "driver"
    PLATFORM = "platform"
    INFOBASE = "infobase"
    LISTENER = "listener"
    FILE = "file"


class DiscoveryStatus(StrEnum):
    INSTALLED = "installed"
    REGISTERED = "registered"
    DETECTED = "detected"
    RUNNING = "running"
    STOPPED = "stopped"
    CLIENT_DETECTED = "client_detected"
    LISTENING = "listening"
    UNSUPPORTED = "unsupported"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class DiscoveryMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    infobase_kind: Literal["file", "server", "published"] | None = None
    driver_major: Literal[17, 18] | None = None
    compatible_driver: bool | None = None
    file_name: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    format_verified: bool | None = None


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    method: DiscoveryMethod
    source_type: SourceType
    object_kind: ObjectKind
    status: DiscoveryStatus
    instance_name: InstanceName | None = None
    version: Version | None = None
    host: Loopback | None = None
    port: Port | None = None
    owner: Annotated[int, Field(strict=True, gt=0)] | None = None
    discriminator: Annotated[int, Field(strict=True, gt=0)] | None = None
    metadata: DiscoveryMetadata = DiscoveryMetadata()


class DiscoveryResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    source_type: SourceType
    product_name: str
    object_kind: ObjectKind
    status: DiscoveryStatus
    confidence: Confidence
    methods: tuple[DiscoveryMethod, ...]
    requires_configuration: bool
    detected_at: AwareDatetime
    version: Version | None = None
    instance_name: InstanceName | None = None
    host: Loopback | None = None
    port: Port | None = None
    metadata: DiscoveryMetadata = DiscoveryMetadata()


class ProviderUnavailable(Exception):
    """The method cannot read its local source on this host."""


class ProviderLimit(Exception):
    """The method reached its observation or traversal limit."""


class DiscoveryProvider(Protocol):
    @property
    def method(self) -> DiscoveryMethod: ...

    def discover(self, checkpoint: Callable[[], None]) -> Iterable[Evidence]: ...


@dataclass(frozen=True, slots=True, init=False)
class ProviderRegistry:
    providers: Mapping[DiscoveryMethod, DiscoveryProvider]

    def __init__(self, providers: Iterable[DiscoveryProvider]) -> None:
        registered: dict[DiscoveryMethod, DiscoveryProvider] = {}
        for provider in providers:
            if provider.method in registered:
                raise ValueError(f"Duplicate discovery method: {provider.method}")
            registered[provider.method] = provider
        object.__setattr__(self, "providers", MappingProxyType(registered))

"""Translate allowlisted Windows inventory into minimal discovery evidence."""

import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.discovery.domain import (
    DiscoveryMetadata,
    DiscoveryMethod,
    DiscoveryStatus,
    Evidence,
    Loopback,
    ObjectKind,
    ProviderRegistry,
    ProviderUnavailable,
    SourceType,
)
from app.discovery.windows import Checkpoint, WindowsInventory

PG = r"SOFTWARE\PostgreSQL\Installations"
SQL = r"SOFTWARE\Microsoft\Microsoft SQL Server"
UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
ODBC = r"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers"
INSTANCE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9 _.$-]{0,62}", re.ASCII)
VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,4}", re.ASCII)
DRIVER = re.compile(r"ODBC Driver (17|18) for SQL Server", re.IGNORECASE)


@dataclass(frozen=True)
class WindowsProvider:
    method: DiscoveryMethod
    collect: Callable[[WindowsInventory, Checkpoint], Iterable[Evidence]]
    inventory: WindowsInventory
    available: bool

    def discover(self, checkpoint: Checkpoint) -> Iterator[Evidence]:
        if not self.available:
            raise ProviderUnavailable
        yield from self.collect(self.inventory, checkpoint)


def platform_registry(
    *, inventory: WindowsInventory | None = None, available: bool | None = None
) -> ProviderRegistry:
    if inventory is None:
        inventory = WindowsInventory()
    if available is None:
        available = sys.platform == "win32"
    return ProviderRegistry(
        WindowsProvider(method, collect, inventory, available)
        for method, collect in (
            (DiscoveryMethod.PROCESSES, processes),
            (DiscoveryMethod.SERVICES, services),
            (DiscoveryMethod.REGISTRY, registry),
            (DiscoveryMethod.CONFIGURATION, configuration),
            (DiscoveryMethod.DRIVERS, drivers),
            (DiscoveryMethod.LISTENERS, listeners),
        )
    )


def processes(
    inventory: WindowsInventory, checkpoint: Checkpoint
) -> Iterator[Evidence]:
    known = {
        "postgres.exe": (SourceType.POSTGRESQL, ObjectKind.PROCESS),
        "sqlservr.exe": (SourceType.SQL_SERVER, ObjectKind.PROCESS),
        "ssms.exe": (SourceType.SSMS, ObjectKind.CLIENT),
        "1cv8.exe": (SourceType.ONE_C, ObjectKind.CLIENT),
        "1cv8c.exe": (SourceType.ONE_C, ObjectKind.CLIENT),
        "ragent.exe": (SourceType.ONE_C, ObjectKind.PROCESS),
    }
    for name, pid in inventory.processes(checkpoint):
        if name not in known or not pid:
            continue
        source, kind = known[name]
        yield Evidence(
            method=DiscoveryMethod.PROCESSES,
            source_type=source,
            object_kind=kind,
            status=DiscoveryStatus.CLIENT_DETECTED
            if kind == ObjectKind.CLIENT
            else DiscoveryStatus.DETECTED,
            owner=pid,
        )


def listeners(
    inventory: WindowsInventory, checkpoint: Checkpoint
) -> Iterator[Evidence]:
    for version, port, pid in inventory.listeners(checkpoint):
        yield Evidence(
            method=DiscoveryMethod.LISTENERS,
            source_type=SourceType.UNKNOWN,
            object_kind=ObjectKind.LISTENER,
            status=DiscoveryStatus.LISTENING,
            host="127.0.0.1" if version == 4 else "::1",
            port=port,
            owner=pid or None,
        )


def services(inventory: WindowsInventory, checkpoint: Checkpoint) -> Iterator[Evidence]:
    for name, state, pid in inventory.services(checkpoint):
        key = name.casefold()
        if key == "mssqlserver" or key.startswith("mssql$"):
            source, kind, instance = (
                SourceType.SQL_SERVER,
                ObjectKind.INSTANCE,
                name.split("$", 1)[-1],
            )
        elif key == "sqlbrowser":
            source, kind, instance = (
                SourceType.SQL_SERVER,
                ObjectKind.PLATFORM,
                "SQLBrowser",
            )
        elif key.startswith("postgresql"):
            source, kind, instance = SourceType.POSTGRESQL, ObjectKind.INSTANCE, name
        elif key.startswith(("1c:enterprise", "1c enterprise", "1с:предприятие")):
            source, kind, instance = SourceType.ONE_C, ObjectKind.PLATFORM, None
        else:
            continue
        yield Evidence(
            method=DiscoveryMethod.SERVICES,
            source_type=source,
            object_kind=kind,
            status={1: DiscoveryStatus.STOPPED, 4: DiscoveryStatus.RUNNING}.get(
                state, DiscoveryStatus.DETECTED
            ),
            instance_name=instance
            if instance and INSTANCE.fullmatch(instance)
            else None,
            owner=pid or None,
        )


def postgres_installs(
    inventory: WindowsInventory, checkpoint: Checkpoint
) -> Iterator[tuple[str, dict[str, str]]]:
    for name in sorted(set(inventory.keys(PG, checkpoint)), key=str.casefold):
        if not INSTANCE.fullmatch(name):
            continue
        values = {
            key: value
            for key, value, _ in inventory.values(
                f"{PG}\\{name}",
                checkpoint,
                names=("Service ID", "Version", "Data Directory"),
            )
        }
        yield name, values


def registry(inventory: WindowsInventory, checkpoint: Checkpoint) -> Iterator[Evidence]:
    for name, data in postgres_installs(inventory, checkpoint):
        instance = data.get("Service ID", name)
        version = data.get("Version", "")
        yield Evidence(
            method=DiscoveryMethod.REGISTRY,
            source_type=SourceType.POSTGRESQL,
            object_kind=ObjectKind.INSTANCE,
            status=DiscoveryStatus.REGISTERED,
            instance_name=instance if INSTANCE.fullmatch(instance) else name,
            version=version if VERSION.fullmatch(version) else None,
        )
    for name, identifier, _ in inventory.values(
        f"{SQL}\\Instance Names\\SQL", checkpoint
    ):
        if not INSTANCE.fullmatch(name) or not re.fullmatch(
            r"MSSQL[0-9]+\.[A-Za-z0-9_$-]+", identifier
        ):
            continue
        sql_version = next(
            (
                value
                for _, value, _ in inventory.values(
                    f"{SQL}\\{identifier}\\Setup", checkpoint, names=("Version",)
                )
                if VERSION.fullmatch(value)
            ),
            None,
        )
        yield Evidence(
            method=DiscoveryMethod.REGISTRY,
            source_type=SourceType.SQL_SERVER,
            object_kind=ObjectKind.INSTANCE,
            status=DiscoveryStatus.REGISTERED,
            instance_name=name,
            version=sql_version,
        )
    for user in (False, True):
        for child in set(inventory.keys(UNINSTALL, checkpoint, current_user=user)):
            if not child or "\\" in child or "/" in child:
                continue
            values = {
                key: value
                for key, value, _ in inventory.values(
                    f"{UNINSTALL}\\{child}",
                    checkpoint,
                    names=("DisplayName", "DisplayVersion"),
                    current_user=user,
                )
            }
            display = values.get("DisplayName", "").casefold()
            if display.startswith(
                (
                    "sql server management studio",
                    "microsoft sql server management studio",
                )
            ):
                source, kind, status = (
                    SourceType.SSMS,
                    ObjectKind.CLIENT,
                    DiscoveryStatus.CLIENT_DETECTED,
                )
            elif display.startswith(("1c:enterprise 8", "1с:предприятие 8")):
                source, kind, status = (
                    SourceType.ONE_C,
                    ObjectKind.PLATFORM,
                    DiscoveryStatus.INSTALLED,
                )
            else:
                continue
            version = values.get("DisplayVersion", "")
            yield Evidence(
                method=DiscoveryMethod.REGISTRY,
                source_type=source,
                object_kind=kind,
                status=status,
                version=version if VERSION.fullmatch(version) else None,
            )


def drivers(inventory: WindowsInventory, checkpoint: Checkpoint) -> Iterator[Evidence]:
    for name, value, view in inventory.values(ODBC, checkpoint):
        matched = DRIVER.fullmatch(name)
        if not matched or value.casefold() != "installed":
            continue
        major: Literal[17, 18] = 18 if matched[1] == "18" else 17
        yield Evidence(
            method=DiscoveryMethod.DRIVERS,
            source_type=SourceType.SQL_SERVER,
            object_kind=ObjectKind.DRIVER,
            status=DiscoveryStatus.INSTALLED,
            metadata=DiscoveryMetadata(
                driver_major=major, compatible_driver=major == 18 and view == 256
            ),
        )


def postgres_settings(
    text: str, checkpoint: Checkpoint
) -> tuple[Loopback | None, int | None]:
    port: int | None = None
    host: Loopback | None = None
    for line in text.splitlines():
        checkpoint()
        key, _, value = line.split("#", 1)[0].partition("=")
        key, value = key.strip(), value.strip().strip("'")
        if key == "port":
            port = (
                int(value)
                if re.fullmatch(r"[0-9]{1,5}", value) and 1 <= int(value) <= 65535
                else None
            )
        elif key == "listen_addresses":
            host = (
                "127.0.0.1"
                if value in ("localhost", "127.0.0.1")
                else "::1"
                if value == "::1"
                else None
            )
    return host, port


def infobases(text: str, checkpoint: Checkpoint) -> Iterator[Evidence]:
    section = 0
    known: set[int] = set()
    for line in text.splitlines():
        checkpoint()
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section += 1
        key, sep, value = line.partition("=")
        if (
            section == 0
            or section in known
            or not sep
            or key.strip().casefold() != "connect"
        ):
            continue
        kind = re.match(r"(?i)\s*(File|Srvr|WS)\s*=", value)
        if kind is None:
            continue
        kinds: dict[str, Literal["file", "server", "published"]] = {
            "file": "file",
            "srvr": "server",
            "ws": "published",
        }
        base_kind = kinds[kind[1].casefold()]
        known.add(section)
        yield Evidence(
            method=DiscoveryMethod.CONFIGURATION,
            source_type=SourceType.ONE_C,
            object_kind=ObjectKind.INFOBASE,
            status=DiscoveryStatus.UNSUPPORTED,
            discriminator=section,
            metadata=DiscoveryMetadata(infobase_kind=base_kind),
        )


def configuration(
    inventory: WindowsInventory, checkpoint: Checkpoint
) -> Iterator[Evidence]:
    appdata = os.environ.get("APPDATA")
    if appdata:
        text = inventory.config(Path(appdata) / "1C" / "1CEStart" / "ibases.v8i")
        if text is not None:
            yield from infobases(text, checkpoint)
    for name, data in postgres_installs(inventory, checkpoint):
        directory = data.get("Data Directory")
        if not directory:
            continue
        text = inventory.config(Path(directory) / "postgresql.conf")
        if text is None:
            continue
        host, port = postgres_settings(text, checkpoint)
        instance = data.get("Service ID", name)
        yield Evidence(
            method=DiscoveryMethod.CONFIGURATION,
            source_type=SourceType.POSTGRESQL,
            object_kind=ObjectKind.INSTANCE,
            status=DiscoveryStatus.REGISTERED,
            instance_name=instance if INSTANCE.fullmatch(instance) else name,
            host=host,
            port=port,
        )

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.discovery.domain import (
    DiscoveryMethod,
    DiscoveryStatus,
    ObjectKind,
    ProviderUnavailable,
    SourceType,
)
from app.discovery.providers import (
    ODBC,
    PG,
    UNINSTALL,
    infobases,
    platform_registry,
    postgres_settings,
)
from app.discovery.windows import Checkpoint, Process, Service, WindowsInventory


def check() -> None:
    pass


class FakeInventory(WindowsInventory):
    def processes(self, checkpoint: Checkpoint) -> Iterator[Process]:
        checkpoint()
        yield Process("postgres.exe", 100)
        yield Process("ssms.exe", 101)
        yield Process("unrelated.exe", 102)

    def services(self, checkpoint: Checkpoint) -> Iterator[Service]:
        checkpoint()
        yield Service("postgresql-x64-17", 1, 0)
        yield Service("MSSQL$SQLEXPRESS", 4, 59)
        yield Service("SQLBrowser", 4, 60)

    def keys(
        self, path: str, checkpoint: Checkpoint, *, current_user: bool = False
    ) -> Iterator[str]:
        checkpoint()
        if path == PG:
            yield "postgresql-x64-17"
        if path == UNINSTALL and current_user:
            yield "ssms-only"

    def values(
        self,
        path: str,
        checkpoint: Checkpoint,
        *,
        names: tuple[str, ...] = (),
        current_user: bool = False,
    ) -> Iterator[tuple[str, str, int]]:
        checkpoint()
        if path == f"{UNINSTALL}\\ssms-only" and current_user:
            yield "DisplayName", "Microsoft SQL Server Management Studio 22", 256
            yield "DisplayVersion", "22.1.0", 256
        elif path == f"{PG}\\postgresql-x64-17":
            yield "Version", "17.2", 256
            yield "Data Directory", "local-test-fixture", 256
        elif path == ODBC:
            yield "ODBC Driver 17 for SQL Server", "Installed", 256
            yield "ODBC Driver 18 for SQL Server", "Installed", 512

    def config(self, path: Path) -> str | None:
        if path.name == "postgresql.conf":
            return "port = 5544\nlisten_addresses = '127.0.0.1'\n# private setting"
        return None


def test_process_evidence_does_not_invent_address_port_or_server() -> None:
    registry = platform_registry(inventory=FakeInventory(), available=True)
    evidence = list(registry.providers[DiscoveryMethod.PROCESSES].discover(check))
    assert [(item.source_type, item.object_kind) for item in evidence] == [
        (SourceType.POSTGRESQL, ObjectKind.PROCESS),
        (SourceType.SSMS, ObjectKind.CLIENT),
    ]
    assert all(item.host is None and item.port is None for item in evidence)


def test_service_status_and_browser_are_distinct() -> None:
    registry = platform_registry(inventory=FakeInventory(), available=True)
    evidence = list(registry.providers[DiscoveryMethod.SERVICES].discover(check))
    assert [
        (item.instance_name, item.object_kind, item.status) for item in evidence
    ] == [
        ("postgresql-x64-17", ObjectKind.INSTANCE, DiscoveryStatus.STOPPED),
        ("SQLEXPRESS", ObjectKind.INSTANCE, DiscoveryStatus.RUNNING),
        ("SQLBrowser", ObjectKind.PLATFORM, DiscoveryStatus.RUNNING),
    ]


def test_ssms_registration_does_not_create_sql_server() -> None:
    registry = platform_registry(inventory=FakeInventory(), available=True)
    evidence = list(registry.providers[DiscoveryMethod.REGISTRY].discover(check))
    assert [item.source_type for item in evidence] == [
        SourceType.POSTGRESQL,
        SourceType.SSMS,
    ]


def test_driver_checks_version_and_registry_view() -> None:
    registry = platform_registry(inventory=FakeInventory(), available=True)
    evidence = list(registry.providers[DiscoveryMethod.DRIVERS].discover(check))
    assert [
        (row.metadata.driver_major, row.metadata.compatible_driver) for row in evidence
    ] == [
        (17, False),
        (18, False),
    ]


def test_1c_returns_only_supported_classification_and_ignores_sensitive_config() -> (
    None
):
    evidence = list(
        infobases(
            '[local]\nConnect=File="private-path";Usr="person";Pwd="SYNTHETIC_SECRET";\n'
            '[server]\nConnect=Srvr="internal-host";Ref="confidential";\n'
            '[published]\nConnect=WS="https://internal.invalid";\n'
            "[bad]\nconnect=nope\n",
            check,
        )
    )
    assert [item.metadata.infobase_kind for item in evidence] == [
        "file",
        "server",
        "published",
    ]
    combined = str([item.model_dump(mode="json") for item in evidence])
    for value in (
        "private-path",
        "person",
        "internal-host",
        "confidential",
        "SYNTHETIC_SECRET",
    ):
        assert value not in combined


def test_postgres_settings_uses_explicit_safe_hints_only() -> None:
    assert postgres_settings("port = xyz\nlisten_addresses = '*'\n", check) == (
        None,
        None,
    )
    assert postgres_settings(
        "port = 5544 # config\nlisten_addresses = 'localhost'", check
    ) == (
        "127.0.0.1",
        5544,
    )


def test_unsupported_platform_reports_unavailable() -> None:
    registry = platform_registry(inventory=FakeInventory(), available=False)
    with pytest.raises(ProviderUnavailable):
        list(registry.providers[DiscoveryMethod.SERVICES].discover(check))

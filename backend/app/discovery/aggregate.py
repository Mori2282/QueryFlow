from collections import defaultdict
from datetime import datetime
from uuid import UUID, uuid5

from app.discovery.domain import (
    Confidence,
    DiscoveryMetadata,
    DiscoveryMethod,
    DiscoveryResult,
    DiscoveryStatus,
    Evidence,
    Loopback,
    ObjectKind,
    SourceType,
)

GroupKey = tuple[SourceType, ObjectKind, str | int]
PRODUCTS = {
    SourceType.POSTGRESQL: "PostgreSQL",
    SourceType.SQL_SERVER: "Microsoft SQL Server",
    SourceType.SSMS: "SQL Server Management Studio",
    SourceType.ONE_C: "1C:Enterprise",
    SourceType.UNKNOWN: "TCP",
    SourceType.SQLITE: "SQLite",
    SourceType.EXCEL: "Excel",
    SourceType.CSV: "CSV",
}
STATUS_ORDER = {
    DiscoveryStatus.UNSUPPORTED: 8,
    DiscoveryStatus.STOPPED: 7,
    DiscoveryStatus.RUNNING: 6,
    DiscoveryStatus.LISTENING: 5,
    DiscoveryStatus.CLIENT_DETECTED: 4,
    DiscoveryStatus.REGISTERED: 3,
    DiscoveryStatus.INSTALLED: 2,
    DiscoveryStatus.DETECTED: 1,
}


def group_key(evidence: Evidence) -> GroupKey:
    identity: str | int = ""
    if evidence.instance_name:
        identity = evidence.instance_name.casefold()
    elif evidence.object_kind == ObjectKind.PROCESS:
        identity = evidence.owner or 0
    elif evidence.object_kind == ObjectKind.DRIVER:
        identity = evidence.metadata.driver_major or 0
    elif evidence.object_kind in (ObjectKind.INFOBASE, ObjectKind.FILE):
        identity = evidence.discriminator or 0
    elif evidence.object_kind in (ObjectKind.PLATFORM, ObjectKind.CLIENT):
        identity = evidence.version or ""
    return evidence.source_type, evidence.object_kind, identity


def aggregate(
    evidence: list[Evidence], job_id: UUID, observed_at: datetime
) -> tuple[list[DiscoveryResult], int, int]:
    groups: dict[GroupKey, list[Evidence]] = defaultdict(list)
    by_owner: dict[int, set[GroupKey]] = defaultdict(set)
    clients: list[Evidence] = []
    processes: list[Evidence] = []
    listeners: list[Evidence] = []
    for item in evidence:
        if item.object_kind == ObjectKind.LISTENER:
            listeners.append(item)
        elif item.object_kind == ObjectKind.PROCESS:
            processes.append(item)
        elif (
            item.object_kind == ObjectKind.CLIENT
            and item.method == DiscoveryMethod.PROCESSES
        ):
            clients.append(item)
        else:
            key = group_key(item)
            groups[key].append(item)
            if item.object_kind == ObjectKind.INSTANCE and item.owner:
                by_owner[item.owner].add(key)
    for item in (*processes, *clients):
        key = group_key(item)
        if item.object_kind == ObjectKind.CLIENT:
            registered = [group for group in groups if group[:2] == key[:2]]
            if len(registered) == 1:
                key = registered[0]
        if item.owner and item.object_kind == ObjectKind.PROCESS:
            matches = {
                candidate
                for candidate in by_owner[item.owner]
                if candidate[0] == item.source_type
            }
            if len(matches) == 1:
                key = next(iter(matches))
            by_owner[item.owner].add(key)
        groups[key].append(item)
    for item in listeners:
        matches = by_owner.get(item.owner or 0, set())
        if len(matches) == 1:
            groups[next(iter(matches))].append(item)
        elif item.port in (1433, 5432):
            key = SourceType.UNKNOWN, ObjectKind.LISTENER, f"{item.host}:{item.port}"
            groups[key].append(item)
    results = [
        summarize(key, rows, job_id, observed_at)
        for key, rows in sorted(groups.items(), key=lambda pair: str(pair[0]))
    ]
    total = sum(len(rows) for rows in groups.values())
    return results, total - len(results), total


def summarize(
    key: GroupKey, rows: list[Evidence], job_id: UUID, observed_at: datetime
) -> DiscoveryResult:
    source, kind, _ = key
    methods = tuple(sorted({item.method for item in rows}))
    confidence = Confidence.LOW
    if len(methods) > 1:
        confidence = Confidence.HIGH
    elif source != SourceType.UNKNOWN and kind != ObjectKind.PROCESS:
        confidence = Confidence.MEDIUM
    preferred = max(rows, key=lambda row: STATUS_ORDER[row.status])
    observed = [row for row in rows if row.method == DiscoveryMethod.LISTENERS]
    inferred = [row for row in rows if row.method == DiscoveryMethod.CONFIGURATION]
    endpoint = observed or inferred
    ports = {row.port for row in endpoint if row.port is not None}
    hosts = {row.host for row in endpoint if row.host is not None}
    host: Loopback | None = next(iter(hosts)) if len(hosts) == 1 else None
    versions = {row.version for row in rows if row.version}
    driver = [row.metadata for row in rows if row.metadata.driver_major]
    metadata = (
        DiscoveryMetadata(
            driver_major=driver[0].driver_major,
            compatible_driver=any(item.compatible_driver for item in driver),
        )
        if driver
        else preferred.metadata
    )
    product = PRODUCTS[source]
    if kind == ObjectKind.FILE and source == SourceType.UNKNOWN:
        product = "File"
    if kind == ObjectKind.DRIVER and metadata.driver_major:
        product = f"ODBC Driver {metadata.driver_major} for SQL Server"
    elif preferred.instance_name == "SQLBrowser":
        product = "SQL Server Browser"
    return DiscoveryResult(
        id=uuid5(job_id, repr(key)),
        source_type=source,
        product_name=product,
        object_kind=kind,
        status=preferred.status,
        confidence=confidence,
        methods=methods,
        requires_configuration=kind
        in (
            ObjectKind.INSTANCE,
            ObjectKind.PROCESS,
            ObjectKind.INFOBASE,
            ObjectKind.LISTENER,
        ),
        detected_at=observed_at,
        version=next(iter(versions)) if len(versions) == 1 else None,
        instance_name=next(
            (row.instance_name for row in rows if row.instance_name), None
        ),
        host=host,
        port=next(iter(ports)) if len(ports) == 1 else None,
        metadata=metadata,
    )

import os
import socket
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.discovery.aggregate import aggregate
from app.discovery.domain import Confidence, Evidence
from app.discovery.domain import DiscoveryMethod as Method
from app.discovery.domain import DiscoveryStatus as Status
from app.discovery.domain import ObjectKind as Kind
from app.discovery.domain import SourceType as Source
from app.discovery.selection import (
    ConsentRequired,
    DiscoveryMode,
    DiscoverySelection,
    InvalidSelection,
    selected_methods,
)
from app.discovery.windows import WindowsInventory


def test_correlates_process_and_listener_only_by_labeled_service_pid() -> None:
    evidence = [
        Evidence(
            method=Method.REGISTRY,
            source_type=Source.SQL_SERVER,
            object_kind=Kind.INSTANCE,
            status=Status.REGISTERED,
            instance_name="SQLEXPRESS",
        ),
        Evidence(
            method=Method.SERVICES,
            source_type=Source.SQL_SERVER,
            object_kind=Kind.INSTANCE,
            status=Status.RUNNING,
            instance_name="sqlexpress",
            owner=20,
        ),
        Evidence(
            method=Method.PROCESSES,
            source_type=Source.SQL_SERVER,
            object_kind=Kind.PROCESS,
            status=Status.DETECTED,
            owner=20,
        ),
        Evidence(
            method=Method.LISTENERS,
            source_type=Source.UNKNOWN,
            object_kind=Kind.LISTENER,
            status=Status.LISTENING,
            owner=20,
            host="127.0.0.1",
            port=60123,
        ),
        Evidence(
            method=Method.LISTENERS,
            source_type=Source.UNKNOWN,
            object_kind=Kind.LISTENER,
            status=Status.LISTENING,
            owner=21,
            host="127.0.0.1",
            port=1433,
        ),
    ]
    job = uuid4()
    now = datetime.now(UTC)
    results, duplicates, count = aggregate(evidence, job, now)
    assert duplicates == 3 and count == 5
    server, listener = results
    assert server.instance_name == "SQLEXPRESS" and server.port == 60123
    assert server.status == Status.RUNNING and server.confidence == Confidence.HIGH
    assert len(server.methods) == 4 and server.requires_configuration
    assert (
        listener.source_type == Source.UNKNOWN and listener.confidence == Confidence.LOW
    )
    assert aggregate(evidence, job, now)[0][0].id == server.id


def test_process_without_listener_and_unrelated_local_socket() -> None:
    results, duplicates, count = aggregate(
        [
            Evidence(
                method=Method.PROCESSES,
                source_type=Source.POSTGRESQL,
                object_kind=Kind.PROCESS,
                status=Status.DETECTED,
                owner=1,
            ),
            Evidence(
                method=Method.LISTENERS,
                source_type=Source.UNKNOWN,
                object_kind=Kind.LISTENER,
                status=Status.LISTENING,
                owner=2,
                host="127.0.0.1",
                port=60000,
            ),
        ],
        uuid4(),
        datetime.now(UTC),
    )
    assert duplicates == 0 and count == 1
    assert results[0].host is None and results[0].port is None


def test_selection_requires_consent_and_explicit_valid_subset() -> None:
    with pytest.raises(ConsentRequired):
        selected_methods(
            DiscoverySelection(consent=False, mode=DiscoveryMode.QUICK, methods=())
        )
    for invalid in [(), (Method.SERVICES, Method.SERVICES)]:
        with pytest.raises(InvalidSelection):
            selected_methods(
                DiscoverySelection(
                    consent=True, mode=DiscoveryMode.SELECTIVE, methods=invalid
                )
            )
    assert selected_methods(
        DiscoverySelection(
            consent=True, mode=DiscoveryMode.SELECTIVE, methods=(Method.LISTENERS,)
        )
    ) == (Method.LISTENERS,)
    assert selected_methods(
        DiscoverySelection(consent=True, mode=DiscoveryMode.QUICK, methods=())
    ) == (
        Method.PROCESSES,
        Method.SERVICES,
        Method.REGISTRY,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows IP Helper table")
def test_windows_tcp_table_reports_own_synthetic_listener_without_connecting() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]
        assert any(
            row.pid == os.getpid() and row.port == port and row.version == 4
            for row in WindowsInventory().listeners(lambda: None)
        )

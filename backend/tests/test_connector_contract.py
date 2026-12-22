from time import monotonic

import pytest

from app.connections.domain import (
    Authentication,
    ConnectionKind,
    ProfileSettings,
    TlsVerification,
)
from app.connectors.domain import (
    ConnectorManifest,
    ConnectorRegistry,
    Deadline,
    ProbeCode,
    ProbeInput,
)
from app.connectors.metadata import SchemaMetadata

TARGET = ProbeInput(
    ProfileSettings(
        kind=ConnectionKind.SQLITE,
        name="Fixture",
        timeout_seconds=5,
        auth=Authentication.NONE,
        tls=TlsVerification.NONE,
    )
)


class Connector:
    manifest = ConnectorManifest(
        kind=ConnectionKind.SQLITE,
        authentication=(Authentication.NONE,),
        dependencies=(),
    )

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.closed = False

    def check(self, target: ProbeInput, deadline: Deadline) -> None:
        try:
            deadline.remaining()
            if self.fail:
                raise RuntimeError("internal-driver-value")
        finally:
            self.closed = True

    def introspect(
        self, target: ProbeInput, schema: str | None, deadline: Deadline
    ) -> SchemaMetadata:
        self.check(target, deadline)
        return SchemaMetadata(
            database="main",
            schema_name=schema,
            schemas=("main",),
            relations=(),
            partial=False,
        )


def test_registry_closes_and_redacts_a_failed_probe() -> None:
    connector = Connector(True)
    result = ConnectorRegistry([connector]).check(
        TARGET, Deadline(monotonic() + 1, lambda: False)
    )
    assert connector.closed
    assert result.code is ProbeCode.INTERNAL_ERROR
    assert "internal-driver-value" not in result.model_dump_json()


def test_registry_distinguishes_deadline_cancel_success_and_missing_driver() -> None:
    connector = Connector()
    registry = ConnectorRegistry([connector])
    assert (
        registry.check(TARGET, Deadline(monotonic() - 1, lambda: False)).code
        is ProbeCode.TIMEOUT
    )
    assert (
        registry.check(TARGET, Deadline(monotonic() + 1, lambda: True)).code
        is ProbeCode.CANCELLED
    )
    assert not connector.closed
    assert (
        registry.check(TARGET, Deadline(monotonic() + 1, lambda: False)).code
        is ProbeCode.OK
    )
    assert connector.closed
    assert (
        ConnectorRegistry([])
        .check(TARGET, Deadline(monotonic() + 1, lambda: False))
        .code
        is ProbeCode.DRIVER_MISSING
    )
    with pytest.raises(ValueError):
        ConnectorRegistry([connector, connector])

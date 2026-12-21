from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.discovery.domain import (
    Confidence,
    DiscoveryMetadata,
    DiscoveryMethod,
    DiscoveryResult,
    DiscoveryStatus,
    Evidence,
    ObjectKind,
    ProviderRegistry,
    SourceType,
)


class EmptyProvider:
    method = DiscoveryMethod.PROCESSES

    def discover(self, checkpoint: Callable[[], None]) -> Iterable[Evidence]:
        checkpoint()
        return ()


def test_registry_resolves_method_and_rejects_duplicate_providers() -> None:
    provider = EmptyProvider()
    registry = ProviderRegistry([provider])
    assert registry.providers[provider.method] is provider
    with pytest.raises(ValueError, match="Duplicate discovery method"):
        ProviderRegistry([provider, provider])


def test_candidate_serializes_only_safe_fields_and_preserves_unknowns() -> None:
    result = DiscoveryResult(
        id=uuid4(),
        source_type=SourceType.POSTGRESQL,
        product_name="PostgreSQL",
        object_kind=ObjectKind.PROCESS,
        status=DiscoveryStatus.DETECTED,
        confidence=Confidence.LOW,
        methods=(DiscoveryMethod.PROCESSES,),
        requires_configuration=True,
        detected_at=datetime.now(UTC),
    )
    payload = result.model_dump(mode="json")
    assert payload["port"] is None and payload["host"] is None
    assert payload["methods"] == ["processes"] and "owner" not in payload


@pytest.mark.parametrize(
    "extra",
    [
        {"host": "192.0.2.1"},
        {"port": 0},
        {"port": "5432"},
        {"version": "text from registry"},
        {"instance_name": "user:password@database"},
        {"raw_config": "SYNTHETIC_SECRET"},
    ],
)
def test_evidence_rejects_unsafe_or_invalid_fields(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Evidence.model_validate(
            {
                "method": "registry",
                "source_type": "postgresql",
                "object_kind": "instance",
                "status": "registered",
                **extra,
            }
        )


def test_metadata_is_an_allowlist() -> None:
    with pytest.raises(ValidationError):
        DiscoveryMetadata.model_validate({"credentials": "SYNTHETIC_SECRET"})

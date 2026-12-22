from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.connections.domain import ConnectionKind


class ValidationStatus(StrEnum):
    APPROVED = "approved"
    BLOCKED = "blocked"


class BlockReason(StrEnum):
    CATALOG_UNAVAILABLE = "catalog_unavailable"
    CATALOG_CHANGED = "catalog_changed"
    INVALID_SQL = "invalid_sql"
    MULTIPLE_STATEMENTS = "multiple_statements"
    QUERY_COMPLEXITY = "query_complexity"
    UNSUPPORTED_SYNTAX = "unsupported_syntax"
    FUNCTION_NOT_ALLOWED = "function_not_allowed"
    WILDCARD_NOT_ALLOWED = "wildcard_not_allowed"
    RELATION_NOT_ALLOWED = "relation_not_allowed"
    COLUMN_NOT_ALLOWED = "column_not_allowed"
    AMBIGUOUS_IDENTIFIER = "ambiguous_identifier"
    ROW_LIMIT = "row_limit"


class ValidationWarning(StrEnum):
    RUNTIME_LIMITS_REQUIRED = "runtime_limits_required"
    SERVER_POLICY_REQUIRED = "server_policy_required"


class GuardModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class UsedRelation(GuardModel):
    schema_name: str
    relation: str
    columns: tuple[str, ...]


class ValidationResult(GuardModel):
    validation_id: UUID
    status: ValidationStatus
    source_id: UUID
    profile_revision: int | None
    dialect: ConnectionKind | None
    query_version: str | None
    canonical_version: str | None
    used_objects: tuple[UsedRelation, ...]
    reasons: tuple[BlockReason, ...]
    warnings: tuple[ValidationWarning, ...]
    catalog_version: UUID | None
    policy_version: UUID | None
    guard_revision: int


@dataclass(frozen=True)
class GuardDecision:
    result: ValidationResult
    canonical_sql: str | None = field(default=None, repr=False)


class RejectedQuery(Exception):
    def __init__(self, reason: BlockReason) -> None:
        super().__init__(reason)
        self.reason = reason

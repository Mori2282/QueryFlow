from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid4

from sqlglot.errors import ErrorLevel, SqlglotError

from app.catalog import CatalogSnapshot, CatalogState, CatalogStatus
from app.connections.repository import ProfileNotFound
from app.sql_guard.contracts import (
    BlockReason,
    GuardDecision,
    RejectedQuery,
    UsedRelation,
    ValidationResult,
    ValidationStatus,
    ValidationWarning,
)
from app.sql_guard.grammar import DIALECTS, MAX_SQL_BYTES, parse_sql
from app.sql_guard.scope import ScopeBinder
from app.storage import StorageUnavailable

GUARD_REVISION = 4


class CatalogReader(Protocol):
    def read(self, source: UUID) -> CatalogState | None: ...


class SqlGuard:
    def __init__(self, catalogs: CatalogReader) -> None:
        self._catalogs = catalogs

    def _snapshot(self, source_id: UUID) -> CatalogSnapshot | None:
        try:
            state = self._catalogs.read(source_id)
        except (ProfileNotFound, StorageUnavailable):
            return None
        if state is None or state.status is not CatalogStatus.READY:
            return None
        snapshot = state.snapshot
        if snapshot is None or snapshot.source_id != source_id:
            return None
        return snapshot

    def validate(self, source_id: UUID, sql: str) -> GuardDecision:
        snapshot = self._snapshot(source_id)
        reason = None
        version = None
        canonical_sql = None
        objects: tuple[UsedRelation, ...] = ()
        try:
            if snapshot is None:
                raise RejectedQuery(BlockReason.CATALOG_UNAVAILABLE)
            binder = ScopeBinder(snapshot)
            kind = snapshot.dialect
            ast = parse_sql(sql, kind)
            binder.bind(ast)
            rendered = ast.sql(
                dialect=DIALECTS[kind],
                comments=False,
                unsupported_level=ErrorLevel.RAISE,
            )
            if len(rendered.encode("utf-8")) > MAX_SQL_BYTES:
                raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
            parsed_again = parse_sql(rendered, kind)
            rebound = ScopeBinder(snapshot)
            rebound.bind(parsed_again)
            if (
                parsed_again.sql(
                    dialect=DIALECTS[kind],
                    comments=False,
                    unsupported_level=ErrorLevel.RAISE,
                )
                != rendered
                or binder.used_objects() != rebound.used_objects()
            ):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)

            current = self._snapshot(source_id)
            if current is None or (
                current.version,
                current.scope_revision,
                current.profile_revision,
            ) != (
                snapshot.version,
                snapshot.scope_revision,
                snapshot.profile_revision,
            ):
                raise RejectedQuery(BlockReason.CATALOG_CHANGED)
            version = sha256(sql.encode("utf-8")).hexdigest()
            canonical_sql = rendered
            objects = binder.used_objects()
        except RejectedQuery as error:
            reason = error.reason
        except (SqlglotError, UnicodeError, ValueError, TypeError, AttributeError):
            # Driver/parser diagnostics and arbitrary literals stay inside the guard.
            reason = BlockReason.INVALID_SQL
        except RecursionError:
            reason = BlockReason.QUERY_COMPLEXITY

        result = ValidationResult(
            validation_id=uuid4(),
            status=ValidationStatus.BLOCKED if reason else ValidationStatus.APPROVED,
            source_id=source_id,
            profile_revision=snapshot.profile_revision if snapshot else None,
            dialect=snapshot.dialect if snapshot else None,
            query_version=version,
            canonical_version=sha256(canonical_sql.encode("utf-8")).hexdigest()
            if canonical_sql is not None
            else None,
            used_objects=objects,
            reasons=(reason,) if reason else (),
            warnings=()
            if reason
            else (
                ValidationWarning.RUNTIME_LIMITS_REQUIRED,
                ValidationWarning.SERVER_POLICY_REQUIRED,
            ),
            catalog_version=snapshot.version if snapshot else None,
            policy_version=snapshot.scope_revision if snapshot else None,
            guard_revision=GUARD_REVISION,
        )
        return GuardDecision(result, canonical_sql)

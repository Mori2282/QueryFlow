from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid4

from sqlglot.errors import SqlglotError

from app.catalog import CatalogSnapshot, CatalogState, CatalogStatus
from app.connections.repository import ProfileNotFound
from app.sql_guard.canonical import canonicalize
from app.sql_guard.contracts import (
    BlockReason,
    GuardDecision,
    RejectedQuery,
    UsedRelation,
    ValidationResult,
    ValidationStatus,
    ValidationWarning,
)
from app.sql_guard.grammar import (
    ast_structure,
    parse_sql,
    require_source_shape,
    validate_tree,
)
from app.sql_guard.scope import ScopeBinder
from app.storage import StorageUnavailable

GUARD_REVISION = 5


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
            kind = snapshot.dialect
            ast, tokens = parse_sql(sql, kind)
            validate_tree(ast, kind)
            require_source_shape(sql, tokens, ast, kind)
            binder = ScopeBinder(snapshot)
            binder.bind(ast)
            rendered = canonicalize(sql, tokens, binder.edits, kind)
            parsed_again, rendered_tokens = parse_sql(rendered, kind)
            validate_tree(parsed_again, kind)
            require_source_shape(rendered, rendered_tokens, parsed_again, kind)
            if ast_structure(parsed_again) != ast_structure(ast):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            rebound = ScopeBinder(snapshot)
            rebound.bind(parsed_again)
            if (
                canonicalize(rendered, rendered_tokens, rebound.edits, kind) != rendered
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

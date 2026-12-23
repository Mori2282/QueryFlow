from dataclasses import dataclass

from sqlglot import exp
from sqlglot.tokenizer_core import Token, TokenType

from app.connections.domain import ConnectionKind
from app.sql_guard.contracts import BlockReason, RejectedQuery
from app.sql_guard.grammar import DIALECTS, IDENTIFIERS


@dataclass(frozen=True)
class IdentifierEdit:
    original: exp.Identifier
    names: tuple[str, ...]


def canonicalize(
    sql: str, tokens: list[Token], edits: list[IdentifierEdit], kind: ConnectionKind
) -> str:
    """Rewrite only bound identifier tokens and trim outer trivia."""
    identifiers = {
        (token.start, token.end): token
        for token in tokens
        if token.token_type in IDENTIFIERS
    }
    replacements: dict[tuple[int, int], str] = {}
    for edit in edits:
        original = edit.original
        span = (original.meta.get("start"), original.meta.get("end"))
        start, end = span
        if not isinstance(start, int) or not isinstance(end, int):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        position = (start, end)
        token = identifiers.get(position)
        if (
            token is None
            or token.text != original.name
            or (token.token_type == TokenType.IDENTIFIER) != bool(original.quoted)
            or position in replacements
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        replacements[position] = ".".join(
            exp.to_identifier(name, quoted=True).sql(dialect=DIALECTS[kind])
            for name in edit.names
        )

    cursor = tokens[0].start
    parts: list[str] = []
    for (start, end), replacement in sorted(replacements.items()):
        parts.extend((sql[cursor:start], replacement))
        cursor = end + 1
    parts.append(sql[cursor : tokens[-1].end + 1])
    return "".join(parts)

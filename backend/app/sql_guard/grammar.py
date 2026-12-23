import logging
from collections.abc import Callable, Collection

from sqlglot import Dialect, exp
from sqlglot.errors import ErrorLevel, ParseError, TokenError
from sqlglot.parser import Parser
from sqlglot.parsers.postgres import PostgresParser
from sqlglot.parsers.sqlite import SQLiteParser
from sqlglot.parsers.tsql import TSQLParser
from sqlglot.tokenizer_core import TokenType

from app.connections.domain import ConnectionKind
from app.sql_guard.contracts import BlockReason, RejectedQuery

# SQLGlot's fallback diagnostics can include the original SQL and its literals.
logging.getLogger("sqlglot").disabled = True

MAX_SQL_BYTES = 16 * 1024
MAX_TOKENS = 1024
MAX_DEPTH = 48
MAX_ROWS = 1000

DIALECTS = {
    ConnectionKind.SQLITE: "sqlite",
    ConnectionKind.POSTGRESQL: "postgres",
    ConnectionKind.SQL_SERVER: "tsql",
}


REQUIRED_LIST_PREFIXES = frozenset(
    {TokenType.SELECT, TokenType.GROUP_BY, TokenType.ORDER_BY, TokenType.PARTITION_BY}
)
CLAUSE_ALIAS_BOUNDARIES = frozenset(
    {TokenType.LIMIT, TokenType.OFFSET, TokenType.WINDOW}
)


class StrictQueryParser(Parser):
    # Keep missing JOIN predicates visible to Guard's required-ON rule.
    ADD_JOIN_ON_TRUE = False
    OPTIONAL_ALIAS_TOKEN_CTE = False

    def _parse_csv[T](
        self, parse_method: Callable[[], T | None], sep: TokenType = TokenType.COMMA
    ) -> list[T]:
        # A token introducing a clause commits the parser to at least one item.
        required = self._prev.token_type in REQUIRED_LIST_PREFIXES
        called = False

        def parse_item() -> T | None:
            nonlocal called
            item = parse_method()
            if item is None and (required or called or self._curr.token_type == sep):
                raise RejectedQuery(BlockReason.INVALID_SQL)
            called = True
            return item

        return super()._parse_csv(parse_item, sep=sep)

    def _require_explicit_alias_name(self) -> None:
        # After AS, SQLGlot can consume a clause keyword as an identifier or
        # return the unaliased node at EOF. Require an identifier token here.
        if self._curr.token_type == TokenType.ALIAS and self._next.token_type not in {
            TokenType.VAR,
            TokenType.IDENTIFIER,
        }:
            raise RejectedQuery(BlockReason.INVALID_SQL)

    def _parse_alias(
        self, this: exp.Expr | None, explicit: bool = False
    ) -> exp.Expr | None:
        if self._curr.token_type in CLAUSE_ALIAS_BOUNDARIES:
            return this
        self._require_explicit_alias_name()
        return super()._parse_alias(this, explicit=explicit)

    def _parse_table_alias(
        self, alias_tokens: Collection[TokenType] | None = None
    ) -> exp.TableAlias | None:
        if self._curr.token_type in CLAUSE_ALIAS_BOUNDARIES:
            return None
        self._require_explicit_alias_name()
        return super()._parse_table_alias(alias_tokens)


class GuardSQLiteParser(StrictQueryParser, SQLiteParser):
    pass


class GuardPostgresParser(StrictQueryParser, PostgresParser):
    pass


class GuardTSQLParser(StrictQueryParser, TSQLParser):
    def _parse_limit(
        self,
        this: exp.Expr | None = None,
        top: bool = False,
        skip_limit_token: bool = False,
    ) -> exp.Expr | None:
        if self._curr.token_type == TokenType.LIMIT:
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        return super()._parse_limit(this, top=top, skip_limit_token=skip_limit_token)

    def _match_text_seq(self, *texts: str, advance: bool = True) -> bool:
        # T-SQL has no explicit NULLS ordering clause. SQLGlot can erase it
        # when it agrees with the dialect's default ordering.
        if texts in {("NULLS", "FIRST"), ("NULLS", "LAST")} and super()._match_text_seq(
            *texts, advance=False
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        return super()._match_text_seq(*texts, advance=advance)


PARSERS = {
    ConnectionKind.SQLITE: GuardSQLiteParser,
    ConnectionKind.POSTGRESQL: GuardPostgresParser,
    ConnectionKind.SQL_SERVER: GuardTSQLParser,
}

REQUIRED_ARGS: dict[type[exp.Expr], tuple[str, ...]] = {
    exp.Select: ("expressions",),
    exp.With: ("expressions",),
    exp.Group: ("expressions",),
    exp.Table: ("this",),
    exp.TableAlias: ("this",),
    exp.Alias: ("alias",),
    exp.Count: ("this",),
    exp.Coalesce: ("expressions",),
}

# Exact node types and accepted argument slots. Unlisted modifiers fail closed.
SYNTAX: dict[type[exp.Expr], str] = {
    exp.Select: "expressions from_ joins where group having order limit distinct with_",
    exp.Union: "this expression distinct with_ order limit",
    exp.With: "expressions",
    exp.CTE: "this alias",
    exp.Table: "this db alias",
    exp.TableAlias: "this",
    exp.Subquery: "this alias",
    exp.Identifier: "this quoted",
    exp.Column: "this table",
    exp.Alias: "this alias",
    exp.Distinct: "expressions",
    exp.From: "this",
    exp.Join: "this on side kind",
    exp.Where: "this",
    exp.Group: "expressions",
    exp.Having: "this",
    exp.Order: "expressions",
    exp.Ordered: "this desc nulls_first",
    exp.Limit: "expression",
    exp.Literal: "this is_string",
    exp.Null: "",
    exp.Boolean: "this",
    exp.Star: "",
    exp.Paren: "this",
    exp.And: "this expression",
    exp.Or: "this expression",
    exp.Not: "this",
    exp.Exists: "this",
    exp.EQ: "this expression",
    exp.NEQ: "this expression",
    exp.GT: "this expression",
    exp.GTE: "this expression",
    exp.LT: "this expression",
    exp.LTE: "this expression",
    exp.Is: "this expression negate",
    exp.Between: "this low high",
    exp.In: "this expressions query",
    exp.Add: "this expression",
    exp.Sub: "this expression",
    exp.Mul: "this expression",
    exp.Div: "this expression typed safe",
    exp.Neg: "this",
    exp.Window: "this partition_by order over",
}

AGGREGATES = {
    exp.Count: "this big_int",
    exp.Sum: "this",
    exp.Avg: "this",
    exp.Min: "this",
    exp.Max: "this",
}
RANKING = {exp.RowNumber: "", exp.Rank: "", exp.DenseRank: ""}
SCALARS = {
    exp.Abs: "this",
    exp.Coalesce: "this expressions",
    exp.Nullif: "this expression",
}

FUNCTIONS = {
    ConnectionKind.SQLITE: AGGREGATES | RANKING | SCALARS,
    ConnectionKind.POSTGRESQL: AGGREGATES | RANKING | SCALARS,
    ConnectionKind.SQL_SERVER: AGGREGATES | RANKING | SCALARS,
}


def parse_sql(sql: str, kind: ConnectionKind) -> exp.Expr:
    if not sql or "\0" in sql:
        raise RejectedQuery(BlockReason.INVALID_SQL)
    if len(sql) > MAX_SQL_BYTES or len(sql.encode("utf-8")) > MAX_SQL_BYTES:
        raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
    dialect = Dialect.get_or_raise(DIALECTS[kind])
    try:
        tokens = dialect.tokenize(sql)
        if len(tokens) > MAX_TOKENS:
            raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
        depth = 0
        for index, token in enumerate(tokens):
            if token.token_type == TokenType.SEMICOLON and index != len(tokens) - 1:
                raise RejectedQuery(BlockReason.MULTIPLE_STATEMENTS)
            if token.token_type == TokenType.L_PAREN:
                depth += 1
                if depth > MAX_DEPTH:
                    raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
            elif token.token_type == TokenType.R_PAREN:
                depth -= 1
                if depth < 0:
                    raise RejectedQuery(BlockReason.INVALID_SQL)
        if depth:
            raise RejectedQuery(BlockReason.INVALID_SQL)
        # A comment on the terminator can otherwise produce a second parser node.
        if tokens and tokens[-1].token_type == TokenType.SEMICOLON:
            tokens.pop()
        parsed = PARSERS[kind](dialect=dialect, error_level=ErrorLevel.RAISE).parse(
            tokens, sql
        )
    except (TokenError, ParseError, UnicodeError):
        raise RejectedQuery(BlockReason.INVALID_SQL) from None
    except RecursionError:
        raise RejectedQuery(BlockReason.QUERY_COMPLEXITY) from None
    if len(parsed) != 1 or parsed[0] is None:
        raise RejectedQuery(BlockReason.INVALID_SQL)
    ast = parsed[0]
    if type(ast) not in {exp.Select, exp.Union}:
        raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
    validate_tree(ast, kind)
    return ast


def validate_tree(ast: exp.Expr, kind: ConnectionKind) -> None:
    accepted = SYNTAX | FUNCTIONS[kind]
    pending = [(ast, 1)]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        if depth > MAX_DEPTH or count > MAX_TOKENS:
            raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
        slots = accepted.get(type(node))
        if slots is None:
            reason = (
                BlockReason.FUNCTION_NOT_ALLOWED
                if isinstance(node, exp.Func)
                else BlockReason.UNSUPPORTED_SYNTAX
            )
            raise RejectedQuery(reason)
        if any(
            name not in slots.split()
            and value is not None
            and value is not False
            and value != []
            and value != ""
            for name, value in node.args.items()
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if node.error_messages() or any(
            not node.args.get(name) for name in REQUIRED_ARGS.get(type(node), ())
        ):
            raise RejectedQuery(BlockReason.INVALID_SQL)
        if isinstance(node, exp.In) and not (
            node.args.get("query") or node.expressions
        ):
            raise RejectedQuery(BlockReason.INVALID_SQL)
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise RejectedQuery(BlockReason.WILDCARD_NOT_ALLOWED)
        if (
            isinstance(node, exp.Literal)
            and node.is_string
            and kind is ConnectionKind.POSTGRESQL
            and "\\" in node.name
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if isinstance(node, exp.Limit):
            value = node.expression
            if (
                not isinstance(value, exp.Literal)
                or value.is_string
                or not value.name.isascii()
                or not value.name.isdecimal()
                or len(value.name) > 4
                or int(value.name) > MAX_ROWS
            ):
                raise RejectedQuery(BlockReason.ROW_LIMIT)
        if isinstance(node, exp.Join):
            if (
                node.side not in {"", "LEFT"}
                or node.kind not in {"", "INNER", "OUTER"}
                or not node.args.get("on")
            ):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if isinstance(node, exp.Window):
            if (
                node.args.get("over") != "OVER"
                or type(node.this) not in AGGREGATES | RANKING
                or (type(node.this) in RANKING and not node.args.get("order"))
            ):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if type(node) in RANKING and not isinstance(node.parent, exp.Window):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        pending.extend((child, depth + 1) for child in node.iter_expressions())

import logging
from collections.abc import Callable, Collection

from sqlglot import Dialect, exp
from sqlglot.errors import ErrorLevel, ParseError, TokenError
from sqlglot.generators.tsql import TSQLGenerator
from sqlglot.parser import Parser
from sqlglot.parsers.postgres import PostgresParser
from sqlglot.parsers.sqlite import SQLiteParser
from sqlglot.parsers.tsql import TSQLParser
from sqlglot.tokenizer_core import Token, TokenType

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
CLAUSE_WORDS = frozenset(
    {
        "GROUP",
        "ORDER",
        "PARTITION",
        "BY",
        "OVER",
        "WINDOW",
        "LIMIT",
        "OFFSET",
        "FETCH",
        "NULLS",
        "FIRST",
        "LAST",
        "FILTER",
        "WITHIN",
    }
)
IDENTIFIERS = frozenset({TokenType.VAR, TokenType.IDENTIFIER})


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

    @staticmethod
    def _is_alias_name(token: Token) -> bool:
        return token.token_type in IDENTIFIERS and (
            token.token_type == TokenType.IDENTIFIER
            or token.text.upper() not in CLAUSE_WORDS
        )

    def _may_parse_alias(self) -> bool:
        if self._curr.token_type == TokenType.ALIAS:
            if not self._is_alias_name(self._next):
                raise RejectedQuery(BlockReason.INVALID_SQL)
            return True
        return (
            self._curr.token_type not in CLAUSE_ALIAS_BOUNDARIES
            and self._is_alias_name(self._curr)
        )

    def _parse_alias(
        self, this: exp.Expr | None, explicit: bool = False
    ) -> exp.Expr | None:
        if not self._may_parse_alias():
            return this
        return super()._parse_alias(this, explicit=explicit)

    def _parse_table_alias(
        self, alias_tokens: Collection[TokenType] | None = None
    ) -> exp.TableAlias | None:
        if not self._may_parse_alias():
            return None
        return super()._parse_table_alias(alias_tokens)

    def _parse_window(
        self, this: exp.Expr | None, alias: bool = False
    ) -> exp.Expr | None:
        if (
            not alias
            and self._curr.token_type == TokenType.OVER
            and self._next.token_type != TokenType.L_PAREN
        ):
            raise RejectedQuery(BlockReason.INVALID_SQL)
        return super()._parse_window(this, alias)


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


def parse_sql(sql: str, kind: ConnectionKind) -> tuple[exp.Expr, list[Token]]:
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
            if any(
                comment.lstrip().startswith(("+", "!")) for comment in token.comments
            ):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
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
    return ast, tokens


class TokenCheckTSQLGenerator(TSQLGenerator):
    # Native T-SQL accepts named projections in derived queries without adding
    # aliases to bare columns. Audit the parse without cross-dialect rewrites.
    TRANSFORMS = {
        node: transform
        for node, transform in TSQLGenerator.TRANSFORMS.items()
        if node not in {exp.CTE, exp.Subquery}
    }


KEYWORD_LISTS = {TokenType.GROUP_BY, TokenType.ORDER_BY, TokenType.PARTITION_BY}
FUNCTION_NAMES = frozenset(node.sql_name() for node in AGGREGATES | RANKING | SCALARS)


def _token_shape(
    sql: str, tokens: list[Token], kind: ConnectionKind, implicit_aliases: set[int]
) -> list[tuple[TokenType, str]]:
    shape: list[tuple[TokenType, str]] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        token_type = token.token_type
        spelling = sql[token.start : token.end + 1]
        if token.start in implicit_aliases:
            shape.append((TokenType.ALIAS, "AS"))
        if (
            kind is ConnectionKind.SQL_SERVER
            and token_type == TokenType.TOP
            and [part.token_type for part in tokens[index + 1 : index + 4]]
            == [TokenType.L_PAREN, TokenType.NUMBER, TokenType.R_PAREN]
        ):
            number = tokens[index + 2]
            shape.extend(
                (
                    (TokenType.TOP, "TOP"),
                    (TokenType.NUMBER, sql[number.start : number.end + 1]),
                )
            )
            index += 4
            continue
        if token_type in KEYWORD_LISTS:
            spelling = " ".join(spelling.split())
        if token_type == TokenType.NEQ and spelling in {"!=", "<>"}:
            spelling = "<>"
        elif (
            token_type == TokenType.VAR
            and spelling.isascii()
            and spelling.upper() in FUNCTION_NAMES
            and index + 1 < len(tokens)
            and tokens[index + 1].token_type == TokenType.L_PAREN
        ):
            spelling = spelling.upper()
        elif token_type not in IDENTIFIERS | {TokenType.STRING, TokenType.NUMBER}:
            # Only ASCII keywords are case insensitive. Keep raw literal and
            # identifier spellings to detect token substitutions or fusion.
            if spelling.isascii() and all(
                char.isalpha() or char == " " for char in spelling
            ):
                spelling = spelling.upper()
        shape.append((token_type, spelling))
        index += 1
    return shape


def require_source_shape(
    sql: str, tokens: list[Token], ast: exp.Expr, kind: ConnectionKind
) -> None:
    """Reject loss of input syntax before schema binding or name rewriting."""
    dialect = Dialect.get_or_raise(DIALECTS[kind])
    generator_type = (
        TokenCheckTSQLGenerator
        if kind is ConnectionKind.SQL_SERVER
        else dialect.generator_class
    )
    rendered = generator_type(
        dialect=dialect, comments=False, unsupported_level=ErrorLevel.RAISE
    ).generate(ast)
    explicit = {
        token.start
        for previous, token in zip(tokens, tokens[1:], strict=False)
        if previous.token_type == TokenType.ALIAS
    }
    implicit_aliases: set[int] = set()
    for alias in ast.find_all(exp.Alias, exp.TableAlias):
        if isinstance(alias.parent, exp.CTE):
            continue
        name = alias.args.get("alias") if isinstance(alias, exp.Alias) else alias.this
        if isinstance(name, exp.Identifier):
            start = name.meta.get("start")
            if isinstance(start, int) and start not in explicit:
                implicit_aliases.add(start)
    if _token_shape(sql, tokens, kind, implicit_aliases) != _token_shape(
        rendered, dialect.tokenize(rendered), kind, set()
    ):
        raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)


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
        if (
            kind is ConnectionKind.SQL_SERVER
            and isinstance(node, exp.Count)
            and node.args.get("big_int")
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if isinstance(node, exp.Distinct):
            parent = node.parent
            if isinstance(parent, exp.Select) and parent.args.get("distinct") is node:
                if node.expressions:
                    raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            elif (
                type(parent) in AGGREGATES
                and parent is not None
                and parent.this is node
            ):
                if len(node.expressions) != 1:
                    raise RejectedQuery(BlockReason.INVALID_SQL)
                if isinstance(parent.parent, exp.Window):
                    raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            else:
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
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
            if (node.side, node.kind) not in {
                ("", ""),
                ("", "INNER"),
                ("LEFT", ""),
                ("LEFT", "OUTER"),
            } or not node.args.get("on"):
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


def ast_structure(value: object) -> object:
    """Compare exact AST arguments without SQLGlot's hash-based equality."""
    if isinstance(value, exp.Expr):
        return type(value), {key: ast_structure(arg) for key, arg in value.args.items()}
    if isinstance(value, list):
        return tuple(ast_structure(item) for item in value)
    return type(value), value

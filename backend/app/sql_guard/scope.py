import re
import unicodedata
from dataclasses import dataclass

from sqlglot import exp

from app.catalog import CatalogSnapshot
from app.connections.domain import ConnectionKind
from app.connectors.metadata import ColumnOrigin, RelationDependency, RelationKind
from app.sql_guard.canonical import IdentifierEdit
from app.sql_guard.contracts import BlockReason, RejectedQuery, UsedRelation

ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "sys", "pg_toast", "temp"}
POSTGRES_TYPES = frozenset(
    {
        "smallint",
        "integer",
        "bigint",
        "numeric",
        "real",
        "double precision",
        "text",
        "character",
        "character varying",
        "boolean",
        "date",
        "timestamp with time zone",
        "timestamp without time zone",
        "time with time zone",
        "time without time zone",
        "uuid",
    }
)
SQL_SERVER_TYPES = frozenset(
    {
        "tinyint",
        "smallint",
        "int",
        "bigint",
        "decimal",
        "numeric",
        "real",
        "float",
        "bit",
        "char",
        "varchar",
        "nchar",
        "nvarchar",
        "date",
        "datetime",
        "datetime2",
        "smalldatetime",
        "datetimeoffset",
        "time",
        "uniqueidentifier",
        "money",
        "smallmoney",
    }
)
BUILTIN_TYPES = {
    ConnectionKind.POSTGRESQL: POSTGRES_TYPES,
    ConnectionKind.SQL_SERVER: SQL_SERVER_TYPES,
}

Fields = tuple[str | None, ...]


@dataclass(frozen=True)
class Relation:
    alias: str
    fields: dict[str, str]
    allowed: frozenset[str]
    physical: str | None = None


class ScopeBinder:
    def __init__(self, snapshot: CatalogSnapshot) -> None:
        self.kind = snapshot.dialect
        schema = snapshot.metadata.schema_name
        if (
            schema is None
            or snapshot.metadata.partial
            or not snapshot.selection
            or schema.lower() in SYSTEM_SCHEMAS
            or (
                self.kind is ConnectionKind.POSTGRESQL
                and schema.lower().startswith("pg_")
            )
            or (self.kind is ConnectionKind.SQLITE and schema != "main")
        ):
            raise RejectedQuery(BlockReason.CATALOG_UNAVAILABLE)
        self.schema = self._trusted_name(schema)
        self.tables = {
            self._key(table.name): table
            for table in snapshot.metadata.relations
            if table.kind is RelationKind.TABLE
        }
        self.allowed = {
            item.relation: frozenset(item.columns) for item in snapshot.selection
        }
        self.accesses: dict[str, set[str]] = {}
        self.edits: list[IdentifierEdit] = []

    def used_objects(self) -> tuple[UsedRelation, ...]:
        return tuple(
            UsedRelation(
                schema_name=self.schema, relation=name, columns=tuple(sorted(fields))
            )
            for name, fields in sorted(self.accesses.items())
        )

    def _key(self, name: str) -> str:
        return (
            name.translate(ASCII_LOWER) if self.kind is ConnectionKind.SQLITE else name
        )

    def _collision_key(self, name: str) -> str:
        if self.kind is ConnectionKind.SQL_SERVER:
            return name.casefold()
        return self._key(name)

    def _trusted_name(self, name: str) -> str:
        size = (
            len(name.encode("utf-16-le")) // 2
            if self.kind is ConnectionKind.SQL_SERVER
            else len(name.encode("utf-8"))
        )
        limit = (
            63
            if self.kind is ConnectionKind.POSTGRESQL
            else 128
            if self.kind is ConnectionKind.SQL_SERVER
            else 256
        )
        if (
            not name
            or size > limit
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in name)
        ):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        if self.kind is ConnectionKind.SQL_SERVER and name.startswith(("#", "@")):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        return name

    def _identifier(self, node: exp.Expr | None) -> str:
        if not isinstance(node, exp.Identifier):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        name = self._trusted_name(node.name)
        if self.kind is ConnectionKind.POSTGRESQL and not node.quoted:
            if not name.isascii():
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            name = name.translate(ASCII_LOWER)
        return name

    @staticmethod
    def _quote(name: str) -> exp.Identifier:
        return exp.to_identifier(name, quoted=True)

    def _bind_identifier(
        self, node: exp.Expr, key: str, name: str, qualifier: str | None = None
    ) -> None:
        original = node.args.get(key)
        if not isinstance(original, exp.Identifier):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        self.edits.append(
            IdentifierEdit(original, (qualifier, name) if qualifier else (name,))
        )
        node.set(key, self._quote(name))

    def _fields(self, names: Fields) -> dict[str, str]:
        fields: dict[str, str] = {}
        used: set[str] = set()
        for name in names:
            if name is None:
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            unique = self._collision_key(name)
            if unique in used:
                raise RejectedQuery(BlockReason.AMBIGUOUS_IDENTIFIER)
            used.add(unique)
            fields[self._key(name)] = name
        return fields

    def _alias(self, node: exp.Expr) -> str | None:
        alias = node.args.get("alias")
        if alias is None:
            return None
        name = self._identifier(alias.this)
        self._bind_identifier(alias, "this", name)
        return name

    def _physical(self, name: str) -> Relation:
        table = self.tables.get(self._key(name))
        if (
            table is None
            or table.dependency is not RelationDependency.STANDALONE
            or not self.allowed.get(table.name)
            or (
                self.kind is ConnectionKind.SQLITE
                and table.name.lower().startswith("sqlite_")
            )
        ):
            raise RejectedQuery(BlockReason.RELATION_NOT_ALLOWED)
        allowed_types = BUILTIN_TYPES.get(self.kind)
        available = frozenset(
            column.name
            for column in table.columns
            if column.name in self.allowed[table.name]
            and column.origin is ColumnOrigin.STORED
            and (
                allowed_types is None
                or re.sub(r"\([0-9 ,]+\)", "", column.data_type).strip()
                in allowed_types
            )
        )
        if not available:
            raise RejectedQuery(BlockReason.COLUMN_NOT_ALLOWED)
        self.accesses.setdefault(table.name, set())
        fields = self._fields(tuple(column.name for column in table.columns))
        return Relation(table.name, fields, available, table.name)

    def _source(self, node: exp.Expr, ctes: dict[str, Relation | None]) -> Relation:
        alias = self._alias(node)
        if isinstance(node, exp.Subquery):
            if alias is None:
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            fields = self._fields(self.bind(node.this, ctes))
            return Relation(alias, fields, frozenset(fields.values()))
        if not isinstance(node, exp.Table):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        name = self._identifier(node.this)
        key = self._key(name)
        schema = node.args.get("db")
        qualifier = None
        if schema is None and key in ctes:
            cte = ctes[key]
            if cte is None:
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            source = cte
        else:
            if schema is not None and self._key(self._identifier(schema)) != self._key(
                self.schema
            ):
                raise RejectedQuery(BlockReason.RELATION_NOT_ALLOWED)
            source = self._physical(name)
            if schema is None:
                qualifier = self.schema
                node.set("db", self._quote(self.schema))
            else:
                self._bind_identifier(node, "db", self.schema)
        self._bind_identifier(node, "this", source.alias, qualifier)
        alias = alias or source.alias
        return Relation(alias, source.fields, source.allowed, source.physical)

    def _column(
        self, node: exp.Column, sources: dict[str, Relation], outputs: dict[str, str]
    ) -> None:
        name = self._identifier(node.this)
        key = self._key(name)
        table = node.args.get("table")
        if table is None and key in outputs:
            self._bind_identifier(node, "this", outputs[key])
            return
        if table is None:
            matches = [source for source in sources.values() if key in source.fields]
            if len(matches) > 1:
                raise RejectedQuery(BlockReason.AMBIGUOUS_IDENTIFIER)
            source = matches[0] if matches else None
        else:
            source = sources.get(self._key(self._identifier(table)))
        column = source.fields.get(key) if source else None
        if source is None or column is None or column not in source.allowed:
            raise RejectedQuery(BlockReason.COLUMN_NOT_ALLOWED)
        source_name = self._trusted_name(source.alias)
        self._bind_identifier(
            node,
            "this",
            self._trusted_name(column),
            source_name if table is None else None,
        )
        if table is None:
            node.set("table", self._quote(source_name))
        else:
            self._bind_identifier(node, "table", source_name)
        if source.physical is not None:
            self.accesses[source.physical].add(column)

    def _expr(
        self,
        node: exp.Expr,
        sources: dict[str, Relation],
        ctes: dict[str, Relation | None],
    ) -> None:
        if isinstance(node, exp.Column):
            self._column(node, sources, {})
        elif isinstance(node, exp.Subquery):
            if node.args.get("alias") or len(self.bind(node.this, ctes)) != 1:
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        elif isinstance(node, exp.Exists):
            self.bind(node.this, ctes)
        elif isinstance(node, (exp.Select, exp.Union, exp.Table)):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        else:
            for child in node.iter_expressions():
                self._expr(child, sources, ctes)

    def _order(
        self,
        order: exp.Expr,
        fields: Fields,
        sources: dict[str, Relation],
        ctes: dict[str, Relation | None],
    ) -> None:
        outputs = self._fields(tuple(name for name in fields if name is not None))
        for item in order.expressions:
            expression = item.this
            if isinstance(expression, exp.Column):
                self._column(expression, sources, outputs)
            elif not sources or isinstance(expression, exp.Literal):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            else:
                self._expr(expression, sources, ctes)

    def bind(
        self, query: exp.Expr, inherited: dict[str, Relation | None] | None = None
    ) -> Fields:
        if not isinstance(query, (exp.Select, exp.Union)):
            raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
        ctes = dict(inherited or {})
        with_clause = query.args.get("with_")
        if with_clause is not None:
            pending: list[tuple[str, exp.Expr]] = []
            taken = {self._collision_key(name) for name in ctes}
            for cte in with_clause.expressions:
                name = self._alias(cte)
                if name is None or self._collision_key(name) in taken:
                    raise RejectedQuery(BlockReason.AMBIGUOUS_IDENTIFIER)
                taken.add(self._collision_key(name))
                ctes[self._key(name)] = None
                pending.append((name, cte.this))
            for name, body in pending:
                cte_fields = self._fields(self.bind(body, ctes))
                ctes[self._key(name)] = Relation(
                    name, cte_fields, frozenset(cte_fields.values())
                )

        if isinstance(query, exp.Union):
            fields = self.bind(query.this, ctes)
            if len(fields) != len(self.bind(query.expression, ctes)):
                raise RejectedQuery(BlockReason.UNSUPPORTED_SYNTAX)
            order = query.args.get("order")
            if order is not None:
                self._order(order, fields, {}, ctes)
            return fields

        return self._select(query, ctes)

    def _select(self, query: exp.Select, ctes: dict[str, Relation | None]) -> Fields:
        sources = {}
        names: set[str] = set()
        base = query.args.get("from_")
        if base is not None:
            source = self._source(base.this, ctes)
            sources[self._key(source.alias)] = source
            names.add(self._collision_key(source.alias))
        joins = query.args.get("joins") or []
        if len(joins) > 8:
            raise RejectedQuery(BlockReason.QUERY_COMPLEXITY)
        for join in joins:
            source = self._source(join.this, ctes)
            key = self._collision_key(source.alias)
            if key in names:
                raise RejectedQuery(BlockReason.AMBIGUOUS_IDENTIFIER)
            names.add(key)
            sources[self._key(source.alias)] = source
            self._expr(join.args["on"], sources, ctes)
        for clause in ("where", "group", "having"):
            child = query.args.get(clause)
            if child is not None:
                self._expr(child, sources, ctes)

        fields: list[str | None] = []
        for item in query.expressions:
            if isinstance(item, exp.Alias):
                name = self._identifier(item.args.get("alias"))
                self._bind_identifier(item, "alias", name)
                self._expr(item.this, sources, ctes)
                fields.append(name)
            else:
                self._expr(item, sources, ctes)
                fields.append(item.name if isinstance(item, exp.Column) else None)
        order = query.args.get("order")
        if order is not None:
            self._order(order, tuple(fields), sources, ctes)
        return tuple(fields)

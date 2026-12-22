from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from app.connectors.domain import Deadline, ProbeCode, ProbeFailure
from app.connectors.metadata import (
    MAX_FIELDS,
    MAX_OBJECTS,
    ColumnMetadata,
    ColumnOrigin,
    ForeignKeyMetadata,
    IndexMetadata,
    KeyMetadata,
    RelationDependency,
    RelationKind,
    RelationMetadata,
    SchemaMetadata,
    visible_relationships,
)

Rows = Sequence[Sequence[Any]]
Read = Callable[[str, tuple[object, ...]], Rows]


@dataclass(frozen=True)
class CatalogQueries:
    schemas: str
    relations: str
    columns: str
    indexes: str
    foreign_keys: str


def read_metadata(
    read: Read,
    queries: CatalogQueries,
    database: str,
    schema: str | None,
    deadline: Deadline,
) -> SchemaMetadata:
    partial = False

    def bounded(
        query: str, args: tuple[object, ...], limit: int, *, complete: bool = False
    ) -> Rows:
        nonlocal partial
        deadline.remaining()
        rows = read(query, args)
        if len(rows) > limit:
            partial = True
            if complete:
                return ()
        return rows[:limit]

    schemas = tuple(row[0] for row in bounded(queries.schemas, (), MAX_OBJECTS))
    relations = []
    if schema is not None:
        if schema not in schemas:
            raise ProbeFailure(ProbeCode.PERMISSION_DENIED)
        for relation_id, name, kind, comment, dependency in bounded(
            queries.relations, (schema,), MAX_OBJECTS
        ):
            try:
                args = (relation_id,)
                columns = tuple(
                    ColumnMetadata(
                        name=column,
                        data_type=datatype,
                        nullable=bool(nullable),
                        comment=description,
                        origin=ColumnOrigin(origin),
                    )
                    for column, datatype, nullable, description, origin in bounded(
                        queries.columns,
                        args,
                        MAX_FIELDS,
                    )
                )
                if not columns:
                    continue
                allowed = {column.name for column in columns}
                primary = None
                unique_keys = []
                indexes = []
                if kind == RelationKind.TABLE:
                    for index, parts in groupby(
                        bounded(queries.indexes, args, MAX_FIELDS, complete=True),
                        key=lambda row: row[0],
                    ):
                        entries = list(parts)
                        _, is_primary, unique, constraint, filtered, _ = entries[0]
                        members = tuple(row[5] for row in entries if row[5] is not None)
                        if not set(members) <= allowed:
                            continue
                        indexes.append(
                            IndexMetadata(
                                name=index,
                                columns=members,
                                unique=bool(unique),
                                partial=bool(filtered),
                                expression=len(members) != len(entries),
                            )
                        )
                        if is_primary and members:
                            primary = KeyMetadata(name=index, columns=members)
                        if constraint and not is_primary and members:
                            unique_keys.append(KeyMetadata(name=index, columns=members))
                foreign = []
                if kind == RelationKind.TABLE:
                    for key, parts in groupby(
                        bounded(
                            queries.foreign_keys,
                            (relation_id, schema),
                            MAX_FIELDS,
                            complete=True,
                        ),
                        key=lambda row: row[0],
                    ):
                        entries = list(parts)
                        members = tuple(row[1] for row in entries)
                        if set(members) <= allowed:
                            foreign.append(
                                ForeignKeyMetadata(
                                    name=key,
                                    columns=members,
                                    target=entries[0][2],
                                    target_columns=tuple(row[3] for row in entries),
                                )
                            )
                relations.append(
                    RelationMetadata(
                        name=name,
                        kind=RelationKind(kind),
                        comment=comment,
                        columns=columns,
                        primary_key=primary,
                        unique_keys=tuple(unique_keys),
                        foreign_keys=tuple(foreign),
                        indexes=tuple(indexes),
                        dependency=RelationDependency(dependency),
                    )
                )
            except ProbeFailure as failure:
                if failure.code is not ProbeCode.PERMISSION_DENIED:
                    raise
                partial = True
    return visible_relationships(
        SchemaMetadata(
            database=database,
            schemas=schemas,
            schema_name=schema,
            relations=tuple(relations),
            partial=partial,
        )
    )


POSTGRES_METADATA = CatalogQueries(
    schemas="""
        SELECT nspname FROM pg_catalog.pg_namespace
        WHERE nspname NOT IN ('information_schema', 'pg_catalog')
          AND left(nspname, 3) <> 'pg_'
          AND pg_catalog.has_schema_privilege(oid, 'USAGE')
        ORDER BY nspname LIMIT 65
    """,
    relations="""
        SELECT c.oid, c.relname,
               CASE WHEN c.relkind IN ('v', 'm') THEN 'view' ELSE 'table' END,
               left(pg_catalog.obj_description(c.oid, 'pg_class'), 512),
               CASE WHEN c.relkind IN ('p', 'v', 'm') OR EXISTS (
                   SELECT 1 FROM pg_catalog.pg_inherits i WHERE i.inhparent = c.oid
               ) THEN 'indirect'
               WHEN c.relkind = 'r' THEN 'standalone' ELSE 'unknown' END
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm')
          AND pg_catalog.has_schema_privilege(n.oid, 'USAGE')
          AND pg_catalog.has_any_column_privilege(c.oid, 'SELECT')
        ORDER BY c.relname LIMIT 65
    """,
    columns="""
        SELECT attname, left(pg_catalog.format_type(atttypid, atttypmod), 256), NOT attnotnull,
               left(pg_catalog.col_description(attrelid, attnum), 512),
               CASE attgenerated WHEN '' THEN 'stored' WHEN 's' THEN 'computed'
                    WHEN 'v' THEN 'computed' ELSE 'unknown' END
        FROM pg_catalog.pg_attribute
        WHERE attrelid = %s AND attnum > 0 AND NOT attisdropped
          AND pg_catalog.has_column_privilege(attrelid, attnum, 'SELECT')
        ORDER BY attnum LIMIT 129
    """,
    indexes="""
        SELECT c.relname, i.indisprimary, i.indisunique,
               EXISTS (SELECT 1 FROM pg_catalog.pg_constraint ck
                       WHERE ck.conindid = i.indexrelid AND ck.contype = 'u'),
               i.indpred IS NOT NULL, a.attname
        FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid
        CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(num, position)
        LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.num
        WHERE i.indrelid = %s AND i.indisvalid AND k.position <= i.indnkeyatts
        ORDER BY c.relname, k.position LIMIT 129
    """,
    foreign_keys="""
        SELECT k.conname, a.attname, target.relname, referenced.attname
        FROM pg_catalog.pg_constraint k
        JOIN pg_catalog.pg_class target ON target.oid = k.confrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = target.relnamespace
        CROSS JOIN LATERAL unnest(k.conkey, k.confkey)
             WITH ORDINALITY AS pair(source, destination, position)
        JOIN pg_catalog.pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = pair.source
        JOIN pg_catalog.pg_attribute referenced
          ON referenced.attrelid = k.confrelid AND referenced.attnum = pair.destination
        WHERE k.conrelid = %s AND n.nspname = %s AND k.contype = 'f'
        ORDER BY k.conname, pair.position LIMIT 129
    """,
)


SQLSERVER_METADATA = CatalogQueries(
    schemas="""
        SELECT TOP (65) s.name FROM sys.schemas s
        WHERE s.name NOT IN (N'sys', N'INFORMATION_SCHEMA', N'guest')
          AND EXISTS (SELECT 1 FROM sys.objects o WHERE o.schema_id = s.schema_id
                      AND o.type IN ('U', 'V') AND o.is_ms_shipped = 0)
        ORDER BY s.name
    """,
    relations="""
        SELECT TOP (65) o.object_id, o.name,
               CASE WHEN o.type = 'V' THEN 'view' ELSE 'table' END,
               CONVERT(nvarchar(512), ep.value),
               CASE o.type WHEN 'U' THEN 'standalone'
                    WHEN 'V' THEN 'indirect' ELSE 'unknown' END
        FROM sys.objects o JOIN sys.schemas s ON o.schema_id = s.schema_id
        LEFT JOIN sys.extended_properties ep ON ep.class = 1 AND ep.major_id = o.object_id
                      AND ep.minor_id = 0 AND ep.name = 'MS_Description'
        WHERE s.name COLLATE Latin1_General_100_BIN2 = ?
          AND o.type IN ('U', 'V') AND o.is_ms_shipped = 0
        ORDER BY o.name
    """,
    columns="""
        SELECT TOP (129) c.name, t.name, c.is_nullable,
               CONVERT(nvarchar(512), ep.value),
               CASE c.is_computed WHEN 0 THEN 'stored'
                    WHEN 1 THEN 'computed' ELSE 'unknown' END
        FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id
        JOIN sys.objects o ON o.object_id = c.object_id
        JOIN sys.schemas s ON s.schema_id = o.schema_id
        LEFT JOIN sys.extended_properties ep ON ep.class = 1 AND ep.major_id = c.object_id
                      AND ep.minor_id = c.column_id AND ep.name = 'MS_Description'
        WHERE c.object_id = ? AND c.is_hidden = 0
          AND HAS_PERMS_BY_NAME(QUOTENAME(s.name) + N'.' + QUOTENAME(o.name),
                  'OBJECT', 'SELECT', c.name, 'COLUMN') = 1
        ORDER BY c.column_id
    """,
    indexes="""
        SELECT TOP (129) i.name, i.is_primary_key, i.is_unique, i.is_unique_constraint,
               i.has_filter, c.name
        FROM sys.indexes i
        JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
        JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
        WHERE i.object_id = ? AND i.name IS NOT NULL AND i.is_disabled = 0
          AND ic.key_ordinal > 0 AND i.is_hypothetical = 0
        ORDER BY i.name, ic.key_ordinal
    """,
    foreign_keys="""
        SELECT TOP (129) f.name, a.name, r.name, b.name
        FROM sys.foreign_keys f
        JOIN sys.foreign_key_columns k ON k.constraint_object_id = f.object_id
        JOIN sys.columns a ON a.object_id = f.parent_object_id AND a.column_id = k.parent_column_id
        JOIN sys.objects r ON r.object_id = f.referenced_object_id
        JOIN sys.schemas s ON s.schema_id = r.schema_id
        JOIN sys.columns b ON b.object_id = r.object_id AND b.column_id = k.referenced_column_id
        WHERE f.parent_object_id = ? AND s.name COLLATE Latin1_General_100_BIN2 = ?
        ORDER BY f.name, k.constraint_column_id
    """,
)

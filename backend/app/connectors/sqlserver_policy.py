"""Closed inventory for a DBA-pinned, single-table SQL Server 2025 reporting DB."""

import json
import re
from hashlib import sha256

from app.connectors.metadata import (
    ColumnOrigin,
    RelationDependency,
    RelationKind,
    SchemaMetadata,
)
from app.connectors.server_metadata import Read, Rows
from app.query_execution.admission_contracts import AdmissionDenied, InventoryBinding

# The administrator and the reader independently compute the same image. Never
# trust the reader's view of an empty catalog as proof that no RLS exists.
_IDENTITY = """
SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),
       CONVERT(nvarchar(64),SERVERPROPERTY('ProductVersion')),
       CONVERT(int,CONNECTIONPROPERTY('local_tcp_port')),
       DB_ID(), DB_NAME(), CONVERT(char(36),r.database_guid), d.collation_name,
       u.principal_id, u.name, CONVERT(varchar(172),u.sid,2)
FROM sys.databases d
JOIN sys.database_recovery_status r ON r.database_id=d.database_id
JOIN sys.database_principals u ON u.name=? AND u.type='U'
WHERE d.database_id=DB_ID() AND d.database_id>4 AND d.is_read_only=1 AND d.state=0
 AND DATABASEPROPERTYEX(DB_NAME(),'Updateability')='READ_ONLY'
 AND d.compatibility_level=170 AND d.source_database_id IS NULL
 AND d.collation_name IN ('Cyrillic_General_CI_AS','Latin1_General_100_BIN2')
 AND CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))=17
 AND @@TRANCOUNT=1 AND XACT_STATE()=1
 AND NOT EXISTS (SELECT 1 FROM sys.security_policies)
 AND NOT EXISTS (SELECT 1 FROM sys.security_predicates)
 AND NOT EXISTS (SELECT 1 FROM sys.objects WHERE is_ms_shipped=0 AND type NOT IN ('U','PK'))
 AND NOT EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id=u.principal_id)
 AND NOT EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id=u.principal_id)
 AND NOT EXISTS (SELECT 1 FROM sys.database_permissions
                 WHERE grantee_principal_id IN (u.principal_id,USER_ID('public')) AND state='D')
"""
_GRANTS = """
SELECT TOP (4) state, permission_name, class, major_id, minor_id
FROM sys.database_permissions WHERE grantee_principal_id=USER_ID(?)
ORDER BY class,major_id,minor_id,permission_name
"""
_TABLE = """
SELECT TOP (2) s.schema_id,s.name,t.object_id,t.name,
 CONVERT(varchar(33),t.create_date,126),CONVERT(varchar(33),t.modify_date,126),
 i.index_id,i.name,p.partition_id,p.hobt_id,ic.column_id
FROM sys.tables t
JOIN sys.schemas s ON s.schema_id=t.schema_id
JOIN sys.indexes i ON i.object_id=t.object_id
JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
JOIN sys.partitions p ON p.object_id=i.object_id AND p.index_id=i.index_id
WHERE t.is_ms_shipped=0 AND s.principal_id=1 AND t.principal_id IS NULL
 AND t.is_memory_optimized=0 AND t.is_external=0 AND t.temporal_type=0
 AND t.ledger_type=0 AND t.is_filetable=0 AND t.is_node=0 AND t.is_edge=0
 AND i.type=1 AND i.is_primary_key=1 AND i.is_disabled=0 AND i.has_filter=0
 AND ic.key_ordinal=1 AND p.partition_number=1 AND p.hobt_id>0
 AND (SELECT COUNT(*) FROM sys.tables WHERE is_ms_shipped=0)=1
 AND (SELECT COUNT(*) FROM sys.indexes WHERE object_id=t.object_id)=1
 AND (SELECT COUNT(*) FROM sys.index_columns WHERE object_id=t.object_id)=1
 AND (SELECT COUNT(*) FROM sys.partitions WHERE object_id=t.object_id)=1
"""
_COLUMNS = """
SELECT TOP (129) c.column_id,c.name,c.is_nullable,c.is_computed,
       LEFT(cc.definition,257),cc.is_persisted,
       CASE WHEN c.system_type_id=56 AND c.user_type_id=56 AND c.is_hidden=0
         AND c.is_masked=0 AND c.encryption_type IS NULL AND c.generated_always_type=0
         AND c.is_sparse=0 AND c.is_column_set=0 AND c.is_filestream=0
         AND HAS_PERMS_BY_NAME(QUOTENAME(s.name)+N'.'+QUOTENAME(t.name),
               'OBJECT','SELECT',c.name,'COLUMN')=1 THEN 1 ELSE 0 END
FROM sys.columns c JOIN sys.tables t ON c.object_id=t.object_id
JOIN sys.schemas s ON s.schema_id=t.schema_id
LEFT JOIN sys.computed_columns cc ON cc.object_id=c.object_id AND cc.column_id=c.column_id
WHERE t.is_ms_shipped=0 ORDER BY c.column_id
"""
_READER = """
SELECT CURRENT_USER
FROM sys.database_principals u
WHERE u.principal_id=USER_ID() AND u.type='U' AND u.sid=SUSER_SID()
 AND ORIGINAL_LOGIN()=SUSER_SNAME() AND IS_SRVROLEMEMBER('sysadmin')=0
 AND IS_MEMBER('db_owner')=0 AND HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION')=1
 AND NOT EXISTS (SELECT 1 FROM sys.fn_my_permissions(NULL,'SERVER')
                 WHERE permission_name NOT IN ('CONNECT SQL','VIEW ANY DATABASE'))
 AND NOT EXISTS (SELECT 1 FROM sys.fn_my_permissions(NULL,'DATABASE')
                 WHERE permission_name NOT IN ('CONNECT','VIEW DEFINITION',
                    'VIEW SECURITY DEFINITION','VIEW PERFORMANCE DEFINITION',
                    'VIEW ANY COLUMN ENCRYPTION KEY DEFINITION','VIEW ANY COLUMN MASTER KEY DEFINITION'))
 AND NOT EXISTS (SELECT 1 FROM sys.user_token WHERE type IN ('ROLE','DATABASE ROLE') AND name<>'public')
 AND NOT EXISTS (
   SELECT 1 FROM sys.tables t JOIN sys.schemas s ON t.schema_id=s.schema_id
   CROSS APPLY sys.fn_my_permissions(QUOTENAME(s.name)+N'.'+QUOTENAME(t.name),'OBJECT') f
   WHERE t.is_ms_shipped=0 AND f.permission_name NOT IN ('SELECT','VIEW DEFINITION'))
"""

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
# An unused non-persisted arithmetic column cannot call code. Never allow
# the query itself, a key or a second computed column to read it.
_OFFSET = re.compile(r"\(\[([A-Za-z_][A-Za-z0-9_]*)\]\+\(([0-9]{1,9})\)\)")


def _matches(metadata: SchemaMetadata, table: Rows, columns: Rows) -> bool:
    if (
        metadata.partial
        or len(metadata.relations) != 1
        or len(table) != 1
        or None in table[0]
    ):
        return False
    relation = metadata.relations[0]
    if (
        relation.kind is not RelationKind.TABLE
        or relation.dependency is not RelationDependency.STANDALONE
        or metadata.schema_name != table[0][1]
        or relation.name != table[0][3]
        or not _NAME.fullmatch(table[0][1])
        or not _NAME.fullmatch(relation.name)
        or not relation.primary_key
        or not 1 <= len(columns) <= 128
        or len(columns) != len(relation.columns)
    ):
        return False
    stored = {c.name for c in relation.columns if c.origin is ColumnOrigin.STORED}
    key = False
    for field, row in zip(relation.columns, columns, strict=True):
        number, name, nullable, computed, definition, persisted, safe = row
        if (
            safe != 1
            or not _NAME.fullmatch(name)
            or field.name != name
            or field.data_type != "int"
            or field.nullable != nullable
            or not isinstance(number, int)
            or number <= 0
        ):
            return False
        if computed == 0:
            if name not in stored or definition is not None or persisted is not None:
                return False
            if number == table[0][-1]:
                key = relation.primary_key.columns == (name,)
        elif computed == 1 and field.origin is ColumnOrigin.COMPUTED and persisted == 0:
            match = _OFFSET.fullmatch(definition or "")
            if not match or match[1] not in stored:
                return False
        else:
            return False
    return key


def _image(
    read: Read, metadata: SchemaMetadata, reader: str
) -> tuple[str, Rows] | None:
    identity = read(_IDENTITY, (reader,))
    if (
        len(identity) != 1
        or None in identity[0]
        or identity[0][4] != metadata.database
        or identity[0][8] != reader
    ):
        return None
    table = read(_TABLE, ())
    columns = read(_COLUMNS, ())
    if not _matches(metadata, table, columns):
        return None
    grants = [tuple(r) for r in read(_GRANTS, (reader,))]
    if len(grants) != 3 or set(grants) != {
        ("G", "CONNECT", 0, 0, 0),
        ("G", "VIEW DEFINITION", 0, 0, 0),
        ("G", "SELECT", 1, table[0][2], 0),
    }:
        return None
    image = (
        [tuple(r) for r in identity],
        grants,
        tuple(table[0]),
        [tuple(r) for r in columns],
        metadata.model_dump(mode="json"),
    )
    return sha256(
        json.dumps(image, separators=(",", ":")).encode()
    ).hexdigest(), identity


def inventory(read: Read, metadata: SchemaMetadata, reader: str) -> str | None:
    image = _image(read, metadata, reader)
    return image[0] if image else None


def binding(
    read: Read,
    metadata: SchemaMetadata,
    host: str,
    *,
    inspected_user: str | None = None,
) -> InventoryBinding:
    """Derive every published identity field from the same v1 image as its hash."""
    if inspected_user is None:
        actor = read(_READER, ())
        if len(actor) != 1 or not actor[0][0]:
            raise AdmissionDenied
        inspected_user = actor[0][0]
    image = _image(read, metadata, inspected_user)
    if not image:
        raise AdmissionDenied
    digest, identity = image
    server, _, port, _, database, guid, _, _, user, sid = identity[0]
    # Binary SID: revision, count, 48-bit authority, little-endian subauthorities.
    raw = bytes.fromhex(sid)
    if len(raw) != 28 or raw[:8] != bytes.fromhex("0105000000000005"):
        raise AdmissionDenied
    account = "S-1-5" + "".join(
        f"-{int.from_bytes(raw[i : i + 4], 'little')}" for i in range(8, 28, 4)
    )
    return InventoryBinding.model_validate(
        dict(
            host=host,
            port=port,
            database=database,
            schema=metadata.schema_name,
            table=metadata.relations[0].name,
            serverName=server,
            databaseGuid=guid.lower(),
            readerSid=account,
            databaseUser=user,
            inventorySha256=digest,
        )
    )


def evidence(read: Read, metadata: SchemaMetadata) -> str | None:
    actor = read(_READER, ())
    if len(actor) != 1 or not actor[0][0]:
        return None
    return inventory(read, metadata, actor[0][0])

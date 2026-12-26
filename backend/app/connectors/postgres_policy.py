"""Private execution evidence for DBA-provisioned PostgreSQL 17 databases."""

import json
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.connectors.metadata import MAX_FIELDS, MAX_OBJECTS, SchemaMetadata

if TYPE_CHECKING:
    from psycopg import Connection

# Match the entire installed policy, including the absence of a WHEN TAG filter.
# A trusted DBA controls this trigger, role administration and shared objects.
_POLICY = """
SELECT e.oid, p.oid, obj_description(e.oid, 'pg_event_trigger'),
       d.oid, current_database(), u.oid, current_user, inet_server_addr()::text,
       inet_server_port(), pg_postmaster_start_time()::text
FROM pg_event_trigger e
JOIN pg_proc p ON p.oid=e.evtfoid
JOIN pg_namespace n ON n.oid=p.pronamespace
JOIN pg_language l ON l.oid=p.prolang
JOIN pg_roles admin ON admin.oid=e.evtowner
JOIN pg_roles u ON u.rolname=session_user
JOIN pg_database d ON d.datname=current_database()
WHERE e.evtname='queryflow_ddl_v1' AND e.evtevent='ddl_command_start'
  AND e.evtenabled='A' AND e.evttags IS NULL
  AND admin.rolsuper AND p.proowner=admin.oid AND n.nspowner=admin.oid
  AND n.nspname='queryflow_policy' AND p.proname='serialize_ddl'
  AND l.lanname='plpgsql' AND NOT p.prosecdef
  AND p.proconfig=ARRAY['search_path=pg_catalog']
  AND p.prosrc='BEGIN PERFORM pg_catalog.pg_advisory_xact_lock(1363563596, 1); END'
  AND current_user=session_user AND u.rolcanlogin AND NOT u.rolsuper
  AND NOT (u.rolcreatedb OR u.rolcreaterole OR u.rolreplication OR u.rolbypassrls)
  AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=u.oid)
  AND NOT has_parameter_privilege('event_triggers','SET')
  AND NOT has_database_privilege(d.oid, 'CREATE,TEMP')
  AND NOT EXISTS (SELECT FROM pg_namespace WHERE has_schema_privilege(oid, 'CREATE'))
  AND NOT EXISTS (
    SELECT FROM pg_class c JOIN pg_namespace s ON s.oid=c.relnamespace
    WHERE c.relkind IN ('r','p','v','m','f') AND s.nspname !~ '^pg_'
      AND (has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
           OR has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')))
  AND NOT EXISTS (SELECT FROM pg_sequence
                  WHERE has_sequence_privilege(seqrelid, 'UPDATE,USAGE'))
  AND current_setting('search_path')='pg_catalog'
  AND current_setting('transaction_read_only')='on'
  AND current_setting('event_triggers')='on'
  AND current_setting('standard_conforming_strings')='on'
  AND current_setting('server_encoding')='UTF8'
  AND current_setting('client_encoding')='UTF8'
  AND NOT pg_is_in_recovery()
"""

# Include every user column, even ones absent from the application selection.
# No inherited reads, expressions, custom access methods, policies or custom types.
_PHYSICAL = """
SELECT n.oid, c.oid, c.relname, c.relfilenode, c.relowner, c.reltablespace,
       a.attnum, a.attname, a.atttypid, a.atttypmod, a.attcollation, a.attnotnull, c.relnatts,
       c.relkind='r' AND c.relpersistence='p' AND am.amname='heap'
       AND NOT (c.relrowsecurity OR c.relforcerowsecurity OR c.relhasrules OR c.relispartition)
       AND NOT EXISTS (SELECT FROM pg_inherits WHERE inhparent=c.oid OR inhrelid=c.oid)
       AND NOT EXISTS (SELECT FROM pg_index i WHERE i.indrelid=c.oid AND
           (i.indexprs IS NOT NULL OR i.indpred IS NOT NULL OR NOT i.indisvalid
            OR EXISTS (SELECT FROM unnest(i.indclass) k WHERE k>=16384)))
       AND a.attgenerated='' AND a.attcollation IN (0,100)
       AND (a.atttypid IN (20,21,23) OR
            (a.atttypid=1043 AND a.atttypmod BETWEEN 5 AND 1028))
       AND has_schema_privilege(n.oid, 'USAGE')
       AND has_column_privilege(c.oid,a.attnum,'SELECT')
       AND NOT has_column_privilege(c.oid,a.attnum,'SELECT WITH GRANT OPTION')
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
JOIN pg_attribute a ON a.attrelid=c.oid
LEFT JOIN pg_am am ON am.oid=c.relam
WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f')
  AND has_any_column_privilege(c.oid,'SELECT') AND a.attnum>0 AND NOT a.attisdropped
ORDER BY c.oid, a.attnum LIMIT %s
"""


def acquire_barrier(db: "Connection[tuple[Any, ...]]") -> bool:
    if db.info.server_version // 10000 != 17 or not db.pgconn.ssl_in_use:
        return False
    with db.execute(
        "SELECT EXISTS (SELECT FROM pg_catalog.pg_event_trigger "
        "WHERE evtname='queryflow_ddl_v1')"
    ) as cur:
        if cur.fetchone() != (True,):
            return False
    # In READ COMMITTED the *next* statement sees all preceding DDL commits.
    with db.execute(
        "SELECT pg_catalog.pg_try_advisory_xact_lock_shared(1363563596, 1)"
    ) as cur:
        if cur.fetchone() != (True,):
            return False
    with db.execute(_POLICY) as cur:
        return cur.fetchone() is not None


def evidence(db: "Connection[tuple[Any, ...]]", metadata: SchemaMetadata) -> str | None:
    if metadata.partial or not metadata.relations or not metadata.schema_name:
        return None
    with db.execute(_POLICY) as cur:
        identity = cur.fetchone()
    if not identity or not identity[2]:
        return None
    try:
        UUID(identity[2])
    except ValueError:
        return None
    limit = MAX_OBJECTS * MAX_FIELDS
    with db.execute(_PHYSICAL, (metadata.schema_name, limit + 1)) as cur:
        rows = cur.fetchall()
    if len(rows) > limit or any(row[-1] is not True for row in rows):
        return None
    expected = {(r.name, c.name) for r in metadata.relations for c in r.columns}
    if {(r[2], r[7]) for r in rows} != expected:
        return None
    payload = (identity, rows, metadata.model_dump(mode="json"))
    return sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()

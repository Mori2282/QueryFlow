-- DBA opt-in for a dedicated PostgreSQL 17 database in a maintenance window.
-- No concurrent sessions during installation/removal. Never run by QueryFlow.
-- The advisory key is reserved in this database for the life of this policy.
BEGIN;
CREATE SCHEMA queryflow_policy;
REVOKE ALL ON SCHEMA queryflow_policy FROM PUBLIC;
CREATE FUNCTION queryflow_policy.serialize_ddl() RETURNS event_trigger
    LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog
    AS 'BEGIN PERFORM pg_catalog.pg_advisory_xact_lock(1363563596, 1); END';
REVOKE ALL ON FUNCTION queryflow_policy.serialize_ddl() FROM PUBLIC;
CREATE EVENT TRIGGER queryflow_ddl_v1 ON ddl_command_start
    EXECUTE FUNCTION queryflow_policy.serialize_ddl();
ALTER EVENT TRIGGER queryflow_ddl_v1 ENABLE ALWAYS;
DO $$
BEGIN
    EXECUTE format('COMMENT ON EVENT TRIGGER queryflow_ddl_v1 IS %L',
                   gen_random_uuid()::text);
END $$;
COMMIT;

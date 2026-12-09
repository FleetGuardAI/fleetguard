-- FleetGuard PostgreSQL Non-Owner Application Role Setup for RLS
-- Run once as a PostgreSQL superuser / database owner before deploying RLS-enforced app connections.
-- Note: Table owners bypass RLS unless FORCE ROW LEVEL SECURITY is set, and superusers / BYPASSRLS
-- roles ALWAYS bypass RLS. Application connections MUST run as this non-owner, NOBYPASSRLS role.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fleetguard_app') THEN
        CREATE ROLE fleetguard_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOBYPASSRLS;
    ELSE
        ALTER ROLE fleetguard_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOBYPASSRLS;
    END IF;
END
$$;

-- Set a strong password via environment/secret manager before connecting over TCP:
-- ALTER ROLE fleetguard_app WITH PASSWORD 'replace-with-strong-secret';

GRANT USAGE ON SCHEMA public TO fleetguard_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fleetguard_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO fleetguard_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fleetguard_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO fleetguard_app;

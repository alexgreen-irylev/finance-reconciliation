-- Run this script as a PostgreSQL superuser (e.g. `postgres`) against the `postgres` database.
-- Creates ONE shared local dev role (`frp_dev`) and 5 separate databases.
-- Note: For production, use one least-privilege role per database (see ADR-005).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'frp_dev') THEN
        CREATE ROLE frp_dev WITH LOGIN PASSWORD 'e4aWI6abi8YDFpj2';
    END IF;
END
$$;

-- CREATE DATABASE cannot run inside a transaction block or DO block.
-- Run each statement below once (skip any that already exist).
CREATE DATABASE intake_db OWNER frp_dev;
CREATE DATABASE reconciliation_db OWNER frp_dev;
CREATE DATABASE discrepancy_db OWNER frp_dev;
CREATE DATABASE reporting_db OWNER frp_dev;
CREATE DATABASE audit_db OWNER frp_dev;

-- Optional: allow the `ai_readonly` MCP role to connect to all 5 databases
GRANT CONNECT ON DATABASE intake_db TO ai_readonly;
GRANT CONNECT ON DATABASE reconciliation_db TO ai_readonly;
GRANT CONNECT ON DATABASE discrepancy_db TO ai_readonly;
GRANT CONNECT ON DATABASE reporting_db TO ai_readonly;
GRANT CONNECT ON DATABASE audit_db TO ai_readonly;

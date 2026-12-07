-- ==============================================================================
-- कॉफी — PostgreSQL Least-Privilege Role & Schema Hardening
-- Run as PostgreSQL superuser during initial cluster provisioning.
-- Replace placeholder passwords via environment/psql -v before execution.
-- ==============================================================================

-- 1. Enforce SCRAM-SHA-256
SET password_encryption = 'scram-sha-256';

-- 2. Create 4 separated roles (never use superuser for the Django app)
CREATE ROLE coffee_dba WITH LOGIN PASSWORD :'dba_password' CREATEDB CREATEROLE NOINHERIT;
CREATE ROLE coffee_migrator WITH LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE coffee_app WITH LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 40;
CREATE ROLE coffee_auditor WITH LOGIN PASSWORD :'auditor_password' NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 10;

-- 3. Restrict public schema
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE coffee_cafe FROM PUBLIC;

GRANT CONNECT ON DATABASE coffee_cafe TO coffee_migrator, coffee_app, coffee_auditor;
GRANT USAGE, CREATE ON SCHEMA public TO coffee_migrator;
GRANT USAGE ON SCHEMA public TO coffee_app, coffee_auditor;

-- 4. Default privileges for tables created by coffee_migrator
ALTER DEFAULT PRIVILEGES FOR ROLE coffee_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO coffee_app;
ALTER DEFAULT PRIVILEGES FOR ROLE coffee_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO coffee_app;
ALTER DEFAULT PRIVILEGES FOR ROLE coffee_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO coffee_auditor;

-- 5. Tamper-resistant append-only permissions on audit & security tables
-- Run after initial Django migrations:
-- REVOKE UPDATE, DELETE, TRUNCATE ON security_auditlog FROM coffee_app;
-- REVOKE UPDATE, DELETE, TRUNCATE ON security_securityevent FROM coffee_app;
-- REVOKE UPDATE, DELETE, TRUNCATE ON payments_processedwebhookevent FROM coffee_app;

-- 6. Statement and idle-in-transaction timeouts for application role
ALTER ROLE coffee_app SET statement_timeout = '10s';
ALTER ROLE coffee_app SET idle_in_transaction_session_timeout = '15s';
ALTER ROLE coffee_auditor SET statement_timeout = '15s';

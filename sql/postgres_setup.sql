-- Idempotent Postgres setup for the warehouse + vector store.
-- Run as the admin/ETL role (on Neon this is the project owner, e.g. etl_admin).
--   etl_admin   : owns all schemas/tables, used by the loader, dbt and document ingestion
--   ai_readonly : the only role the assistant uses; SELECT on marts + rag, nothing else
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS intermediate;
CREATE SCHEMA IF NOT EXISTS marts;
CREATE SCHEMA IF NOT EXISTS rag;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ai_readonly') THEN
    EXECUTE format('CREATE ROLE ai_readonly LOGIN PASSWORD %L', current_setting('app.ai_readonly_password'));
  END IF;
END $$;

ALTER ROLE ai_readonly SET default_transaction_read_only = on;
ALTER ROLE ai_readonly SET statement_timeout = '15s';
ALTER ROLE ai_readonly SET search_path = marts, rag, public;  -- public holds the pgvector type + operators

REVOKE ALL ON SCHEMA raw, staging, intermediate FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA marts, rag TO ai_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA marts, rag TO ai_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA marts GRANT SELECT ON TABLES TO ai_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA rag GRANT SELECT ON TABLES TO ai_readonly;

-- PII: the blanket grant above includes every column, so narrow it again for tables with PII columns.
-- ai_readonly may read every column of marts.dim_accounts except admin_email / admin_phone; even a query
-- that slipped past the app's SQL guardrail is refused by the database. (dbt re-applies the same rule in
-- a post-hook whenever it rebuilds the table.)
DO $$
DECLARE cols text;
BEGIN
  IF to_regclass('marts.dim_accounts') IS NOT NULL THEN
    SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position) INTO cols
    FROM information_schema.columns
    WHERE table_schema = 'marts' AND table_name = 'dim_accounts' AND column_name NOT IN ('admin_email', 'admin_phone');
    EXECUTE 'REVOKE SELECT ON marts.dim_accounts FROM ai_readonly';
    EXECUTE format('GRANT SELECT (%s) ON marts.dim_accounts TO ai_readonly', cols);
  END IF;
END $$;

"""One command to stand up everything:
synthetic data -> (postgres: role/schema setup + raw load) -> dbt build -> document index."""

from __future__ import annotations

import os
import sys
from urllib.parse import unquote, urlparse

from assistant.config import ROOT, get_settings


def _dbt_env_from_url(url: str) -> None:
    u = urlparse(url)
    os.environ.update(
        PGHOST=u.hostname or "localhost",
        PGPORT=str(u.port or 5432),
        PGUSER=unquote(u.username or ""),
        PGPASSWORD=unquote(u.password or ""),
        PGDATABASE=(u.path or "/").lstrip("/") or "postgres",
        PGSSLMODE="require" if "sslmode=require" in url or "neon.tech" in url else "prefer",
    )


def run_postgres_setup(url: str, ai_password: str) -> None:
    import psycopg

    with psycopg.connect(url, autocommit=True) as con:
        con.execute("SELECT set_config('app.ai_readonly_password', %s, false)", (ai_password,))
        con.execute((ROOT / "sql" / "postgres_setup.sql").read_text())


def main() -> None:
    s = get_settings()
    sys.path.insert(0, str(ROOT / "scripts"))
    from generate_data import generate

    raw = ROOT / "data" / "raw"
    pg = s.warehouse_backend == "postgres"
    print("1/4 generating synthetic data ...", generate(raw))

    if pg:
        if not s.database_url:
            raise SystemExit("WAREHOUSE_BACKEND=postgres requires DATABASE_URL (admin/ETL role).")
        from assistant.load_raw import load_raw_postgres

        print("2/4 postgres setup (schemas, pgvector, ai_readonly role) + raw load ...")
        run_postgres_setup(s.database_url, s.ai_readonly_password)
        print("    ", load_raw_postgres(raw, s.database_url))
        _dbt_env_from_url(s.database_url)
    else:
        print("2/4 duckdb backend: raw CSVs are read directly by dbt sources")
        os.environ["DUCKDB_PATH"] = str(s.duckdb_path)
        os.environ["RAW_DATA_DIR"] = str(raw)

    print(f"3/4 dbt build (target={s.warehouse_backend}) ...")
    from dbt.cli.main import dbtRunner

    dbt_dir = str(ROOT / "dbt")
    res = dbtRunner().invoke(
        ["build", "--project-dir", dbt_dir, "--profiles-dir", dbt_dir, "--target", s.warehouse_backend, "--quiet"]
    )
    if not res.success:
        raise SystemExit(f"dbt build failed: {res.exception}")

    print("4/4 indexing knowledge base ...")
    from assistant.ingest import main as ingest

    ingest()
    if pg:  # re-apply grants so ai_readonly can read everything dbt + ingestion just (re)created
        run_postgres_setup(s.database_url, s.ai_readonly_password)
    print('Done. Try: assistant ask "Which Enterprise accounts breached SLA in October 2026?"')


if __name__ == "__main__":
    main()

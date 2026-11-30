from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]

    @property
    def row_count(self) -> int:
        return len(self.rows)

    def to_markdown(self, max_rows: int = 25) -> str:
        if not self.rows:
            return "(0 rows)"

        def fmt(v):
            if isinstance(v, float):
                return f"{v:,.2f}"
            if isinstance(v, Decimal):
                return f"{v:,.2f}" if v % 1 else f"{int(v):,}"
            if isinstance(v, (date, datetime)):
                return v.isoformat()[:10]
            return "" if v is None else str(v)

        out = ["| " + " | ".join(self.columns) + " |", "|" + "---|" * len(self.columns)]
        out += ["| " + " | ".join(fmt(v) for v in r) + " |" for r in self.rows[:max_rows]]
        if self.row_count > max_rows:
            out.append(f"... ({self.row_count - max_rows} more rows)")
        return "\n".join(out)

    def to_records(self) -> list[dict]:
        def j(v):
            if isinstance(v, Decimal):
                return float(v)
            if isinstance(v, (date, datetime)):
                return v.isoformat()
            return v

        return [{c: j(v) for c, v in zip(self.columns, r, strict=True)} for r in self.rows]


EXISTING_TABLES_SQL = (
    "SELECT lower(table_schema || '.' || table_name) FROM information_schema.tables "
    "WHERE table_schema NOT IN ('information_schema', 'pg_catalog')"
)


class Warehouse:
    """Read-only DuckDB access. The connection itself refuses writes (defence in depth)."""

    def __init__(self, path: Path):
        if not Path(path).exists():
            raise FileNotFoundError(f"Warehouse not found at {path}. Run `make bootstrap` first.")
        self.path = path

    def existing_tables(self) -> set[str]:
        return {r[0] for r in self.query(EXISTING_TABLES_SQL).rows}

    def query(self, sql: str) -> QueryResult:
        with duckdb.connect(str(self.path), read_only=True) as con:
            con.execute("SET enable_external_access = false")
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            return QueryResult(cols, [list(r) for r in cur.fetchall()])


class PostgresWarehouse:
    """Connects as the SELECT-only role. Read-only is enforced three ways: the role has only SELECT
    grants, the session is set read-only, and every query runs in a read-only transaction with a
    statement timeout."""

    def __init__(self, database_url: str, statement_timeout_ms: int = 15000):
        if not database_url:
            raise FileNotFoundError("DATABASE_URL_READONLY is not set for the postgres backend.")
        self.url, self.timeout = database_url, statement_timeout_ms

    def existing_tables(self) -> set[str]:
        return {r[0] for r in self.query(EXISTING_TABLES_SQL).rows}

    def query(self, sql: str) -> QueryResult:
        import psycopg

        with psycopg.connect(self.url, autocommit=False) as con:
            con.read_only = True
            with con.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = {int(self.timeout)}")
                cur.execute(sql)
                cols = [d.name for d in cur.description]
                rows = [list(r) for r in cur.fetchall()]
            con.rollback()
        return QueryResult(cols, rows)

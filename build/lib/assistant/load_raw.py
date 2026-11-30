"""Load the raw CSV extracts into Postgres schema `raw` (all columns as text; typing happens in
dbt staging models, the usual ELT pattern). Uses COPY for speed."""

from __future__ import annotations

import csv
from pathlib import Path


def load_raw_postgres(raw_dir: Path, database_url: str) -> dict[str, int]:
    import psycopg

    counts = {}
    with psycopg.connect(database_url) as con, con.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS raw")
        for f in sorted(Path(raw_dir).glob("*.csv")):
            table = f.stem
            with f.open() as fh:
                header = next(csv.reader(fh))
            cols = ", ".join(f'"{c}" text' for c in header)
            cur.execute(f"DROP TABLE IF EXISTS raw.{table} CASCADE")
            cur.execute(f"CREATE TABLE raw.{table} ({cols})")
            with f.open("rb") as fh, cur.copy(f"COPY raw.{table} FROM STDIN WITH (FORMAT csv, HEADER true)") as cp:
                while data := fh.read(1 << 16):
                    cp.write(data)
            cur.execute(f"SELECT count(*) FROM raw.{table}")
            counts[table] = cur.fetchone()[0]
    return counts

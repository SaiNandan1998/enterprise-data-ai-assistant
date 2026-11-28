"""One command to stand up everything: synthetic data -> dbt warehouse -> document index."""

from __future__ import annotations

import os
import sys

from assistant.config import ROOT, get_settings


def main() -> None:
    s = get_settings()
    sys.path.insert(0, str(ROOT / "scripts"))
    from generate_data import generate

    raw = ROOT / "data" / "raw"
    print("1/3 generating synthetic data ...", generate(raw))

    print("2/3 building warehouse with dbt ...")
    os.environ["DUCKDB_PATH"] = str(s.duckdb_path)
    os.environ["RAW_DATA_DIR"] = str(raw)
    from dbt.cli.main import dbtRunner

    dbt_dir = str(ROOT / "dbt")
    res = dbtRunner().invoke(["build", "--project-dir", dbt_dir, "--profiles-dir", dbt_dir, "--quiet"])
    if not res.success:
        raise SystemExit(f"dbt build failed: {res.exception}")

    print("3/3 indexing knowledge base ...")
    from assistant.ingest import main as ingest

    ingest()
    print('Done. Try: assistant ask "Which Enterprise accounts breached SLA in October 2026?"')


if __name__ == "__main__":
    main()

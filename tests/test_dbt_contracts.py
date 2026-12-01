"""dbt layer: prove the data tests catch the traps, not just pass on clean data.

Builds the project on DuckDB from a corrupted copy of the raw extracts (duplicate account key,
overlapping subscription periods, an unmapped enum value, an account with no recent usage, a timestamp
with an offset) and checks each problem is caught or handled the documented way."""

import csv
import os
import re
import shutil
import subprocess
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
DBT = ROOT / "dbt"


def _append(path: Path, row: dict) -> None:
    with path.open() as f:
        header = next(csv.reader(f))
    with path.open("a", newline="") as f:
        csv.DictWriter(f, header).writerow({k: row.get(k, "") for k in header})


def _rows(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def _dbt(*args, env) -> subprocess.CompletedProcess:
    """Run dbt in its own process (isolated adapter state and DuckDB file locks), like CI does."""
    cmd = [
        shutil.which("dbt") or "dbt",
        *args,
        "--project-dir",
        str(DBT),
        "--profiles-dir",
        str(DBT),
        "--target",
        "duckdb",
    ]
    return subprocess.run(cmd, env={**os.environ, **env}, capture_output=True, text=True, cwd=DBT)


@pytest.fixture(scope="module")
def corrupted(tmp_path_factory, built_environment):
    tmp = tmp_path_factory.mktemp("dbt")
    raw = tmp / "raw"
    shutil.copytree(ROOT / "data" / "raw", raw)
    accounts, subs, tickets = (
        _rows(raw / "accounts.csv"),
        _rows(raw / "subscriptions.csv"),
        _rows(raw / "support_tickets.csv"),
    )
    _append(raw / "accounts.csv", accounts[0])  # 1. duplicate key -> fan-out in every fact joined to accounts
    s = next(r for r in subs if not r["end_date"])
    _append(
        raw / "subscriptions.csv", s | {"subscription_id": "SUB-OVERLAP", "start_date": s["start_date"]}
    )  # 2. SCD2 overlap
    _append(raw / "support_tickets.csv", tickets[0] | {"ticket_id": "TKT-P0", "priority": "P0"})  # 3. unmapped enum
    _append(
        raw / "support_tickets.csv", tickets[1] | {"ticket_id": "TKT-TZ", "created_at": "2026-10-15T01:30:00+02:00"}
    )  # 4. offset
    # 5. an active account with no usage rows at all
    active = {r["account_id"] for r in subs if not r["end_date"]}
    usage = _rows(raw / "product_usage.csv")
    victim = sorted(active)[3]
    with (raw / "product_usage.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(usage[0]))
        w.writeheader()
        w.writerows(r for r in usage if r["account_id"] != victim)

    env = {"RAW_DATA_DIR": str(raw), "DUCKDB_PATH": str(tmp / "wh.duckdb")}
    _dbt("seed", env=env)
    _dbt("run", env=env)  # models build even though the data is bad; tests run separately so none is skipped
    test = _dbt("test", env=env)
    failed = set(re.findall(r" FAIL \d+ (\S+)", test.stdout))
    return {"failed": failed, "db": tmp / "wh.duckdb", "victim": victim, "log": test.stdout}


def test_duplicate_key_and_fan_out_are_caught(corrupted):
    f = corrupted["failed"]
    assert "unique_stg_accounts_account_id" in f
    assert any(n.startswith("row_count_matches_fct_invoices") for n in f)  # the fan-out itself is caught too


def test_overlapping_scd2_periods_are_caught(corrupted):
    assert any(n.startswith("no_overlapping_ranges_stg_subscriptions") for n in corrupted["failed"])


def test_unmapped_enum_is_caught(corrupted):
    f = corrupted["failed"]
    assert any(n.startswith("accepted_values_stg_support_tickets_priority") for n in f)
    assert "not_null_fct_support_tickets_first_response_target_minutes" in f  # no SLA target for P0


def test_offset_timestamp_is_converted_to_utc(corrupted):
    with duckdb.connect(str(corrupted["db"]), read_only=True) as c:
        ts = c.execute(
            "SELECT created_at, created_date FROM marts.fct_support_tickets WHERE ticket_id = 'TKT-TZ'"
        ).fetchone()
    assert str(ts[0]) == "2026-10-14 23:30:00" and str(ts[1]) == "2026-10-14"  # previous UTC day


def test_missing_usage_is_not_reported_as_healthy(corrupted):
    with duckdb.connect(str(corrupted["db"]), read_only=True) as c:
        status, risk = c.execute(
            "SELECT usage_data_status, risk_status FROM marts.mart_account_health WHERE account_id = ?",
            [corrupted["victim"]],
        ).fetchone()
    assert status == "no_usage_data" and risk != "healthy"


def test_clean_data_passes_every_test(built_environment, tmp_path):
    """The same suite is green on the real extracts (bootstrap runs `dbt build`)."""
    env = {"RAW_DATA_DIR": str(ROOT / "data" / "raw"), "DUCKDB_PATH": str(tmp_path / "clean.duckdb")}
    res = _dbt("build", env=env)
    assert res.returncode == 0, res.stdout[-3000:]

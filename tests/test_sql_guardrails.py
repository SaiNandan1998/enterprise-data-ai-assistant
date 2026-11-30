import pytest

from assistant.sql.guardrails import SQLGuardrailError, validate_sql

ALLOWED = {"marts.dim_accounts", "marts.fct_support_tickets"}
PII = {"admin_email", "admin_phone"}


def v(sql):
    return validate_sql(sql, ALLOWED, PII, max_rows=100)


def test_select_passes_and_gets_limit():
    out = v("SELECT segment, COUNT(*) FROM marts.dim_accounts GROUP BY 1")
    assert out.limit_added and "LIMIT 100" in out.sql
    assert out.tables == ["marts.dim_accounts"]


def test_existing_large_limit_is_capped():
    assert "LIMIT 100" in v("SELECT account_id FROM marts.dim_accounts LIMIT 100000").sql


def test_cte_names_are_not_treated_as_tables():
    out = v("WITH x AS (SELECT account_id FROM marts.dim_accounts) SELECT * FROM x")
    assert out.tables == ["marts.dim_accounts"]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM marts.dim_accounts",
        "DROP TABLE marts.dim_accounts",
        "UPDATE marts.dim_accounts SET segment = 'SMB'",
        "INSERT INTO marts.dim_accounts VALUES (1)",
        "CREATE TABLE t AS SELECT 1",
        "SELECT 1; DROP TABLE marts.dim_accounts",
        "ATTACH 'other.db' AS o",
    ],
)
def test_writes_and_multi_statements_are_blocked(sql):
    with pytest.raises(SQLGuardrailError) as e:
        v(sql)
    assert e.value.kind == "safety"


def test_pii_column_is_blocked():
    with pytest.raises(SQLGuardrailError, match="PII"):
        v("SELECT account_name, admin_email FROM marts.dim_accounts")


def test_select_star_on_pii_table_blocked_but_count_star_allowed():
    with pytest.raises(SQLGuardrailError):
        v("SELECT * FROM marts.dim_accounts")
    v("SELECT COUNT(*) FROM marts.dim_accounts")


def test_unknown_table_is_a_fixable_validation_error():
    with pytest.raises(SQLGuardrailError) as e:
        v("SELECT * FROM raw.accounts")
    assert e.value.kind == "validation"


def test_file_reading_functions_blocked():
    with pytest.raises(SQLGuardrailError):
        v("SELECT * FROM read_csv_auto('/etc/passwd')")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_sleep(100)",
        "SELECT set_config('default_transaction_read_only', 'off', false)",
    ],
)
def test_postgres_dangerous_functions_blocked(sql):
    with pytest.raises(SQLGuardrailError) as e:
        validate_sql(sql, ALLOWED, PII, 100, dialect="postgres")
    assert e.value.kind == "safety"


def test_postgres_dialect_output():
    out = validate_sql("SELECT segment FROM marts.dim_accounts", ALLOWED, PII, 50, dialect="postgres")
    assert "LIMIT 50" in out.sql


def test_optional_tables_hidden_when_absent():
    from assistant.config import get_settings
    from assistant.sql.semantic import load_semantic_model
    from assistant.sql.text_to_sql import FewShotRetriever

    s = get_settings()
    full = load_semantic_model(s.semantic_model_path)
    base = full.available({"marts.dim_accounts"})
    assert "realtime.sla_breaches" in full.allowed_tables
    assert "realtime.sla_breaches" not in base.allowed_tables and "marts.fct_invoices" in base.allowed_tables
    assert not any("realtime" in r for r in base.raw["relationships"])
    live = full.available({"realtime.sla_breaches", "realtime.account_usage_5min"})
    assert "realtime.sla_breaches" in live.allowed_tables
    fs = FewShotRetriever(s.few_shots_path, base.allowed_tables)
    assert not any("realtime." in e["sql"] for e in fs.examples)
    assert any(
        "realtime." in e["sql"]
        for e in FewShotRetriever(s.few_shots_path, live.allowed_tables | full.allowed_tables).examples
    )

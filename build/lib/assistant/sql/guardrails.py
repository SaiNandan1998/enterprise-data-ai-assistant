"""Static analysis of LLM-generated SQL before it touches the warehouse.

Defence in depth: (1) this AST check, (2) a read-only DuckDB connection, (3) a row cap.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

FORBIDDEN = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Merge,
    exp.Command,
    exp.Copy,
    exp.Pragma,
    exp.TruncateTable,
    exp.Grant,
    exp.Attach,
    exp.Detach,
    exp.Set,
    exp.Use,
    exp.Transaction,
)
FORBIDDEN_FUNCS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "httpfs",
    "getenv",
    "sniff_csv",
    # postgres file / server / session manipulation
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
    "pg_sleep",
    "set_config",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "query_to_xml",
}


class SQLGuardrailError(ValueError):
    """kind='safety' -> refuse, never retry. kind='validation' -> feed back to the LLM to fix."""

    def __init__(self, message: str, kind: str = "validation"):
        super().__init__(message)
        self.kind = kind


@dataclass
class ValidatedSQL:
    sql: str
    tables: list[str]
    limit_added: bool


def validate_sql(
    sql: str,
    allowed_tables: set[str],
    pii_columns: set[str],
    max_rows: int,
    tables_with_pii: set[str] | None = None,
    dialect: str = "duckdb",
) -> ValidatedSQL:
    tables_with_pii = tables_with_pii if tables_with_pii is not None else {"marts.dim_accounts"}
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise SQLGuardrailError("Empty SQL.")
    try:
        statements = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.ParseError as e:
        raise SQLGuardrailError(f"SQL does not parse: {e}") from e
    if len(statements) != 1 or statements[0] is None:
        raise SQLGuardrailError("Exactly one SQL statement is allowed.", "safety")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise SQLGuardrailError(f"Only read-only SELECT queries are allowed (got {type(tree).__name__}).", "safety")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN):
            raise SQLGuardrailError(f"Forbidden operation: {type(node).__name__}.", "safety")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            fname = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if fname in FORBIDDEN_FUNCS:
                raise SQLGuardrailError(f"Function '{fname}' is not allowed.", "safety")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = []
    for t in tree.find_all(exp.Table):
        if not t.name:  # table functions etc.
            raise SQLGuardrailError("Table functions are not allowed.", "safety")
        full = ".".join(p for p in (t.db, t.name) if p).lower()
        if t.name.lower() in cte_names and not t.db:
            continue
        if full not in allowed_tables:
            raise SQLGuardrailError(
                f"Table '{full}' is not in the allowlist. Allowed: {', '.join(sorted(allowed_tables))}."
            )
        tables.append(full)

    for col in tree.find_all(exp.Column):
        if col.name.lower() in pii_columns:
            raise SQLGuardrailError(f"Column '{col.name}' is PII and cannot be queried.", "safety")
    # SELECT * / t.* directly over a PII table would project PII columns. COUNT(*) is fine, and
    # SELECT * over a CTE is fine because the CTE's own columns were already checked above.
    for sel in tree.find_all(exp.Select):
        if not any(
            isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
            for e in sel.expressions
        ):
            continue
        direct = {
            ".".join(p for p in (t.db, t.name) if p).lower()
            for t in sel.find_all(exp.Table)
            if t.find_ancestor(exp.Select) is sel
        }
        if direct & tables_with_pii:
            raise SQLGuardrailError("SELECT * on a table with PII columns is not allowed; list columns explicitly.")

    limit_added = False
    if isinstance(tree, exp.Select):
        existing = tree.args.get("limit")
        if existing is None:
            tree = tree.limit(max_rows)
            limit_added = True
        else:
            try:
                n = int(existing.expression.this)
                if n > max_rows:
                    tree = tree.limit(max_rows)
            except (AttributeError, ValueError, TypeError):
                pass
    return ValidatedSQL(sql=tree.sql(dialect=dialect, pretty=True), tables=sorted(set(tables)), limit_added=limit_added)

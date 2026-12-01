"""Row-level security for generated SQL.

A user's scope (e.g. a customer success manager who may only see their own accounts) is enforced by
rewriting the *validated* query before it runs: every reference to an account-level table, wherever
it appears (FROM, JOIN, CTE, subquery, UNION branch), is replaced by a filtered subquery:

    marts.fct_invoices i
      ->  (SELECT <cols> FROM marts.fct_invoices
           WHERE account_id IN (SELECT account_id FROM marts.dim_accounts WHERE csm_owner = 'Taylor Kim')) AS i

The model never sees or writes the filter, so no prompt can remove it, and the scope value comes from
the authenticated session (a literal built by sqlglot, so it can't inject SQL). Tables without
account_id (e.g. ops.dq_results) carry no customer rows and stay unscoped.

In production the same rule would also be a Postgres row-level-security policy keyed on a session
setting; this layer keeps DuckDB and Postgres behaving the same and is what the tests exercise.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from assistant.sql.semantic import SemanticModel

OWNER_TABLE = "marts.dim_accounts"


@dataclass(frozen=True)
class AccessScope:
    label: str = "Data team (all accounts)"
    csm_owner: str | None = None  # None = unrestricted

    @property
    def restricted(self) -> bool:
        return self.csm_owner is not None


UNRESTRICTED = AccessScope()


def _filtered(table: str, cols: list[str], scope: AccessScope, dialect: str) -> exp.Expression:
    owner = exp.Literal.string(scope.csm_owner or "")
    if table == OWNER_TABLE:
        where = exp.EQ(this=exp.column("csm_owner"), expression=owner)
    else:
        sub = exp.select("account_id").from_(OWNER_TABLE).where(exp.EQ(this=exp.column("csm_owner"), expression=owner))
        where = exp.column("account_id").isin(query=sub)
    # explicit columns, never *: the database grants no SELECT on PII columns
    return exp.select(*[exp.column(c) for c in cols]).from_(table).where(where)


def apply_scope(sql: str, scope: AccessScope, semantic: SemanticModel, dialect: str = "duckdb") -> str:
    if not scope.restricted:
        return sql
    scoped = {
        t["name"].lower(): [c["name"] for c in t["columns"] if not c.get("pii")]
        for t in semantic.tables
        if any(c["name"] == "account_id" for c in t["columns"])
    }
    tree = sqlglot.parse_one(sql, read=dialect)
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}

    def rewrite(node):
        if not isinstance(node, exp.Table) or not node.name:
            return node
        full = ".".join(p for p in (node.db, node.name) if p).lower()
        if (node.name.lower() in ctes and not node.db) or full not in scoped:
            return node
        alias = node.alias or node.name
        return exp.Subquery(
            this=_filtered(full, scoped[full], scope, dialect), alias=exp.TableAlias(this=exp.to_identifier(alias))
        )

    return tree.transform(rewrite).sql(dialect=dialect)


def list_scopes(warehouse) -> list[AccessScope]:
    """The personas offered in the demo UI. In production the scope comes from the SSO identity."""
    rows = warehouse.query(f"SELECT DISTINCT csm_owner FROM {OWNER_TABLE} WHERE csm_owner IS NOT NULL ORDER BY 1").rows
    return [UNRESTRICTED] + [AccessScope(f"CSM: {r[0]} (own accounts only)", r[0]) for r in rows]

"""Deterministic handling of the chatbot edge cases that an LLM tends to get confidently wrong.

  * ambiguous business terms  -> apply the documented default and state the assumption
  * data we don't track       -> say so and point to the closest data, instead of a near-miss query
  * questions too vague to act on -> ask a clarifying question with concrete options
  * empty results             -> explain why (e.g. a filter value that doesn't exist) instead of "no data"
  * oversized input / output  -> cap the question length; flag results that hit the row cap

These run before or after the LLM, so their behaviour is testable without a model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

MAX_QUESTION_CHARS = 2000

VAGUE = re.compile(
    r"^\s*(how are we doing|how('?s| is) (it|business|everything) (going|looking)|show me (the )?(data|numbers|stuff)|"
    r"any insights?|what('?s| is) (new|up|happening)|tell me something( interesting)?|give me (a |an )?(update|overview)|"
    r"numbers\??|stats\??|report\??)\s*[?.!]*\s*$",
    re.I,
)
CLARIFY_OPTIONS = [
    "What is our current ARR by segment?",
    "Which accounts are at risk and why?",
    "How did MRR trend over the last 6 months?",
    "What is the SLA breach rate by plan this quarter?",
]


@dataclass
class Assumption:
    term: str
    text: str


def find_assumptions(question: str, semantic_raw: dict) -> list[Assumption]:
    ql = question.lower()
    out = []
    for t in semantic_raw.get("ambiguous_terms", []):
        if re.search(t["pattern"], ql) and not any(u in ql for u in t.get("unless", [])):
            out.append(Assumption(t["term"], t["assumption"]))
    return out


def find_unavailable(question: str, semantic_raw: dict) -> dict | None:
    ql = question.lower()
    for t in semantic_raw.get("not_available", []):
        if re.search(t["pattern"], ql) and not any(u in ql for u in t.get("unless_any", [])):
            return t
    return None


def needs_clarification(question: str) -> bool:
    return bool(VAGUE.match(question))


def clarify_message() -> str:
    opts = "\n".join(f"- {o}" for o in CLARIFY_OPTIONS)
    return f"Could you narrow that down? I can answer specific questions about customers, revenue, usage, support and policy, for example:\n{opts}"


def unavailable_message(item: dict) -> str:
    return (
        f"The warehouse doesn't track {item['topic']}, so I can't answer that without guessing. "
        f"The closest data I have is {item['closest']}. Want me to use that instead?"
    )


# --------------------------------------------------------------------------- empty results
def _equality_filters(sql: str, dialect: str) -> list[tuple[str, str, str]]:
    """(table, column, literal) for simple `col = 'value'` filters whose table can be resolved."""
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except sqlglot.errors.ParseError:
        return []
    aliases = {}
    for t in tree.find_all(exp.Table):
        full = ".".join(p for p in (t.db, t.name) if p).lower()
        if t.db:
            aliases[(t.alias or t.name).lower()] = full
    single = next(iter(set(aliases.values()))) if len(set(aliases.values())) == 1 else None
    out = []
    for eq in tree.find_all(exp.EQ):
        col, lit = eq.this, eq.expression
        if isinstance(lit, exp.Column) and isinstance(col, exp.Literal):
            col, lit = lit, col
        if not (isinstance(col, exp.Column) and isinstance(lit, exp.Literal) and lit.is_string):
            continue
        table = aliases.get(col.table.lower()) if col.table else single
        if table:
            out.append((table, col.name, lit.this))
    return out


def explain_empty(sql: str, run_query, dialect: str = "duckdb", max_values: int = 12) -> str:
    """Find a filter value that matches nothing and list the values that do exist.
    `run_query` must apply the same access scope as the main query (no leaking other users' values)."""
    for table, column, value in _equality_filters(sql, dialect):
        probe = (
            exp.select(exp.column(column))
            .distinct()
            .from_(table)
            .where(exp.column(column).is_(exp.null()).not_())
            .order_by(exp.column(column))
            .limit(max_values + 1)
            .sql(dialect=dialect)
        )
        try:
            values = [str(r[0]) for r in run_query(probe).rows]
        except Exception:
            continue
        if values and value not in values:
            close = [v for v in values if v.lower() == value.lower()]
            hint = f" Did you mean '{close[0]}'?" if close else ""
            shown = ", ".join(values[:max_values]) + (" ..." if len(values) > max_values else "")
            return f"No rows matched because {column} = '{value}' doesn't exist.{hint} Valid values: {shown}."
    return (
        "The query ran but returned no rows: nothing matched these filters in the period covered "
        "(the warehouse is as of 2026-10-31, realtime tables are minutes old). Try widening the date range "
        "or removing a filter."
    )

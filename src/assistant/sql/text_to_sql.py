"""Text-to-SQL agent: semantic-layer context + dynamic few-shots -> LLM -> guardrails ->
execute -> on fixable errors, self-correct by feeding the error back (bounded retries)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from rank_bm25 import BM25Okapi

from assistant.agent.prompts import SQL_SYSTEM, SQL_USER
from assistant.llm.base import LLMClient
from assistant.observability.tracing import Trace
from assistant.rag.text import tokenize
from assistant.sql.guardrails import SQLGuardrailError, validate_sql
from assistant.sql.scope import UNRESTRICTED, AccessScope, apply_scope
from assistant.sql.semantic import SemanticModel
from assistant.sql.warehouse import QueryResult

_SQL_BLOCK = re.compile(r"```(?:sql)?\s*(.+?)```", re.S | re.I)
_CANNOT = re.compile(r"CANNOT_ANSWER\s*:?\s*(.*)", re.I)


def extract_sql(text: str) -> str:
    m = _SQL_BLOCK.search(text)
    return (m.group(1) if m else text).strip()


@dataclass
class SQLOutcome:
    sql: str | None = None
    result: QueryResult | None = None
    error: str | None = None
    blocked: bool = False
    attempts: list[dict] = field(default_factory=list)
    unanswerable: str | None = None  # model says the schema can't answer this (reason)
    executed_sql: str | None = None  # what actually ran, after the row-level scope rewrite
    scope: str = UNRESTRICTED.label
    truncated: bool = False  # result hit the row cap: totals over the shown rows are incomplete


def _tables_in(sql: str) -> set[str]:
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.ParseError:
        return set()
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    return {
        ".".join(p for p in (t.db, t.name) if p).lower()
        for t in tree.find_all(exp.Table)
        if t.name and t.name.lower() not in ctes
    }


class FewShotRetriever:
    def __init__(self, path: Path, allowed_tables: set[str] | None = None):
        examples = yaml.safe_load(Path(path).read_text())["examples"]
        if allowed_tables is not None:  # never show the model an example over a table it can't query
            examples = [e for e in examples if _tables_in(e["sql"]) <= allowed_tables]
        self.examples = examples
        self.bm25 = BM25Okapi([tokenize(e["question"]) for e in self.examples])

    def top(self, question: str, k: int = 4) -> list[dict]:
        scores = self.bm25.get_scores(tokenize(question))
        order = sorted(range(len(self.examples)), key=lambda i: -scores[i])[:k]
        return [self.examples[i] for i in order]


class TextToSQL:
    def __init__(
        self,
        llm: LLMClient,
        warehouse,
        semantic: SemanticModel,
        few_shots: FewShotRetriever,
        max_rows: int = 200,
        max_retries: int = 2,
        dialect: str = "duckdb",
    ):
        self.llm, self.wh, self.sem, self.fs = llm, warehouse, semantic, few_shots
        self.max_rows, self.max_retries, self.dialect = max_rows, max_retries, dialect
        engine = "PostgreSQL" if dialect == "postgres" else "DuckDB"
        self.system = SQL_SYSTEM.format(schema=semantic.render(dialect)).replace("DuckDB SQL", f"{engine} SQL")

    def query_scoped(self, sql: str, scope: AccessScope = UNRESTRICTED):
        return self.wh.query(apply_scope(sql, scope, self.sem, self.dialect))

    def run(self, question: str, trace: Trace, scope: AccessScope = UNRESTRICTED) -> SQLOutcome:
        out = SQLOutcome(scope=scope.label)
        examples = self.fs.top(question)
        ex_text = "\n\n".join(
            f"### Example\nQ: {e['question']}\nSQL:\n```sql\n{e['sql'].strip()}\n```" for e in examples
        )
        feedback = ""
        for attempt in range(1 + self.max_retries):
            with trace.span("sql.generate", attempt=attempt) as sp:
                r = self.llm.complete(
                    self.system, SQL_USER.format(examples=ex_text, question=question, feedback=feedback)
                )
                sp.input_tokens, sp.output_tokens = r.input_tokens, r.output_tokens
                candidate = extract_sql(r.text)
                sp.metadata["sql"] = candidate
            if m := _CANNOT.search(candidate if "CANNOT_ANSWER" in candidate.upper() else ""):
                out.unanswerable = m.group(1).strip(" -") or "the schema has no data for this"
                out.attempts.append({"attempt": attempt, "sql": candidate, "status": "unanswerable"})
                return out
            record = {"attempt": attempt, "sql": candidate}
            try:
                with trace.span("sql.guardrail"):
                    v = validate_sql(
                        candidate,
                        self.sem.allowed_tables,
                        self.sem.pii_columns,
                        self.max_rows,
                        self.sem.tables_with_pii,
                        self.dialect,
                    )
                with trace.span("sql.execute", tables=v.tables, scope=scope.label) as sp:
                    executed = apply_scope(v.sql, scope, self.sem, self.dialect)
                    res = self.wh.query(executed)
                    sp.metadata["rows"] = res.row_count
                out.sql, out.result, out.error, out.executed_sql = v.sql, res, None, executed
                out.truncated = res.row_count >= self.max_rows
                out.attempts.append(record | {"status": "ok"})
                return out
            except SQLGuardrailError as e:
                out.attempts.append(
                    record | {"status": "blocked" if e.kind == "safety" else "invalid", "error": str(e)}
                )
                out.sql, out.error = candidate, str(e)
                if e.kind == "safety":
                    out.blocked = True
                    return out
            except Exception as e:  # execution error (bad column, type mismatch...)
                out.attempts.append(record | {"status": "error", "error": str(e)})
                out.sql, out.error = candidate, f"{type(e).__name__}: {e}"
            feedback = (
                f"PREVIOUS ATTEMPT:\n```sql\n{candidate}\n```\nERROR: {out.error}\n"
                "Fix the query and return only the corrected SQL."
            )
        return out

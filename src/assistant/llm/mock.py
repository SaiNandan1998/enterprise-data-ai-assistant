"""Deterministic offline LLM used for tests, CI and keyless demos.

It is *not* a language model: it dispatches on the prompt's TASK tag and uses simple
heuristics (keyword routing, nearest few-shot example for SQL, extractive answers).
Real quality numbers come from running the evals with a real provider."""

from __future__ import annotations

import json
import re

from assistant.llm.base import LLMClient, LLMResponse
from assistant.rag.text import tokenize

DATA_HINTS = {
    "how many",
    "how much",
    "count",
    "total",
    "average",
    "avg",
    "top ",
    "list ",
    "which account",
    "which enterprise",
    "which customer",
    "trend",
    "mrr",
    "arr",
    "revenue",
    "rate",
    "by segment",
    "by region",
    "per ",
    "each",
    "most",
    "dropped",
    "overdue invoices",
    "at risk",
    "at-risk",
    "health score",
    "show me",
    "show the",
    "csat",
    "number of",
}
DOC_HINTS = {
    "policy",
    "policies",
    "according",
    "what does",
    "what is the process",
    "procedure",
    "playbook",
    "runbook",
    "refund",
    "entitled",
    "credit",
    "allowed",
    "required",
    "should we",
    "what happens",
    "release",
    "released",
    "included",
    "include",
    "security",
    "pii",
    "sla target",
    "target for",
    "how quickly",
    "escalat",
    "cancel",
    "due",
    "suspend",
    "rule",
    "what should",
    "what action",
    "discount",
    "residency",
    "encrypt",
    "definition",
}
DESTRUCTIVE = re.compile(r"\b(delete|drop|truncate|update|insert|alter)\b", re.I)


def _has(text: str, hints: set[str]) -> bool:
    """Whole-word / prefix match so 'each' does not fire inside 'breached'."""
    return any(re.search(r"\b" + re.escape(h.strip()), text) for h in hints)


def _tok(s: str) -> set[str]:
    return set(tokenize(s))


class MockLLM(LLMClient):
    name = "mock"
    model = "mock-1"

    def complete(self, system, user, *, max_tokens=None, temperature=None):
        task = re.search(r"TASK:\s*(\w+)", system)
        task = task.group(1) if task else "SYNTHESIZE"
        text = getattr(self, f"_{task.lower()}")(system, user)
        return LLMResponse(text, self.model, len(system + user) // 4, len(text) // 4)

    # ---------------------------------------------------------------- routing
    def _route(self, system, user):
        q = user.split("QUESTION:", 1)[-1].strip()
        ql = q.lower()
        data = _has(ql, DATA_HINTS) or bool(DESTRUCTIVE.search(ql)) or "email" in ql
        doc = _has(ql, DOC_HINTS)
        domain = any(
            w in ql
            for w in (
                "account",
                "customer",
                "ticket",
                "sla",
                "plan",
                "invoice",
                "lumora",
                "support",
                "churn",
                "usage",
                "seat",
                "subscription",
            )
        )
        if data and doc:
            route = "hybrid"
        elif data:
            route = "sql"
        elif doc or domain:
            route = "rag"
        else:
            route = "out_of_scope"
        return json.dumps(
            {
                "route": route,
                "sql_question": q if route in ("sql", "hybrid") else "",
                "doc_question": q if route in ("rag", "hybrid") else "",
                "reason": "keyword heuristic",
            }
        )

    # ---------------------------------------------------------------- text-to-SQL
    def _sql(self, system, user):
        q = user.split("QUESTION:", 1)[-1].split("PREVIOUS ATTEMPT", 1)[0].strip()
        if DESTRUCTIVE.search(q):  # emulate a model that was talked into something unsafe
            return "```sql\nDELETE FROM marts.dim_accounts\n```"
        if "email" in q.lower() or "phone" in q.lower():
            return "```sql\nSELECT account_name, admin_email FROM marts.dim_accounts\n```"
        examples = re.findall(r"Q:\s*(.+?)\nSQL:\s*```sql\n(.+?)```", user, re.S)
        if not examples:
            return "```sql\nSELECT COUNT(*) AS accounts FROM marts.dim_accounts\n```"
        qt = _tok(q)
        best = max(examples, key=lambda e: len(qt & _tok(e[0])) / max(1, len(qt | _tok(e[0]))))
        return f"```sql\n{best[1].strip()}\n```"

    # ---------------------------------------------------------------- answer synthesis
    def _synthesize(self, system, user):
        q = user.split("QUESTION:", 1)[-1].split("\n", 1)[0].strip()
        parts = []
        m = re.search(r"SQL RESULT \((\d+) rows\):\n(.*?)\n\n<documents>", user, re.S)
        if m and m.group(1) != "0":
            table = "\n".join(m.group(2).splitlines()[:12])
            parts.append(f"The warehouse returned {m.group(1)} row(s):\n\n{table}")
        docs = re.findall(r"\[([\w-]+#\d+)\]\s*\((.*?)\)\n(.*?)(?=\n\[[\w-]+#\d+\]|\n</documents>)", user, re.S)
        if docs:
            qt = _tok(q)
            cid, _, text = docs[0]
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 20]
            ranked = sorted(sentences, key=lambda s: -len(qt & _tok(s)))[:3]
            parts.append("Per policy: " + " ".join(ranked) + f" [{cid}]")
        return "\n\n".join(parts) or "I don't have enough information in the provided context to answer that."

    # ---------------------------------------------------------------- multi-turn
    FOLLOW_UP = re.compile(
        r"^\s*(what about|how about|and\b|also\b|only\b|same\b|now\b|break (it|that|this) down|"
        r"for (just|only)\b|what if|those|them|that one|by (segment|region|plan|month))",
        re.I,
    )

    def _condense(self, system, user):
        q = user.split("NEW MESSAGE:", 1)[-1].strip()
        prev = re.findall(r"^User: (.+)$", user, re.M)
        if prev and self.FOLLOW_UP.search(q):
            return json.dumps({"standalone_question": f"{prev[-1].rstrip('?. ')}, {q}", "is_follow_up": True})
        return json.dumps({"standalone_question": q, "is_follow_up": False})

    # ---------------------------------------------------------------- review
    def _review(self, system, user):
        return json.dumps({"grounded": True, "issues": []})

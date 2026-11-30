"""LangGraph orchestration.

input_guard -> router -> ┬─ sql_agent ─┐
                         ├─ rag_agent ─┼─> synthesize -> review -> END
                         └─ (hybrid: both in parallel)
out_of_scope / blocked ---------------> respond -> END
"""

from __future__ import annotations

import operator
import re
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from assistant.agent.prompts import REVIEW_SYSTEM, REVIEW_USER, ROUTER_SYSTEM, SYNTH_SYSTEM, SYNTH_USER
from assistant.config import Settings
from assistant.guardrails.injection import detect_injection
from assistant.guardrails.pii import mask_pii
from assistant.llm.base import LLMClient
from assistant.llm.providers import parse_json
from assistant.observability.tracing import Trace
from assistant.rag.retriever import HybridRetriever, RetrievedChunk
from assistant.sql.text_to_sql import SQLOutcome, TextToSQL

ROUTES = {"sql", "rag", "hybrid", "out_of_scope"}


class State(TypedDict, total=False):
    question: str
    trace: Trace
    route: str
    route_reason: str
    sql_question: str
    doc_question: str
    sql: SQLOutcome
    chunks: list[RetrievedChunk]
    answer: str
    citations: list[str]
    review: dict
    warnings: Annotated[list[str], operator.add]


class AssistantGraph:
    def __init__(self, llm: LLMClient, text_to_sql: TextToSQL, retriever: HybridRetriever, s: Settings):
        self.llm, self.t2s, self.retriever, self.s = llm, text_to_sql, retriever, s
        self.graph = self._build()

    # ------------------------------------------------------------------ nodes
    def input_guard(self, st: State) -> State:
        with st["trace"].span("guard.input") as sp:
            hits = detect_injection(st["question"])
            sp.metadata["injection_hits"] = hits
        if hits:
            return {
                "route": "blocked",
                "route_reason": "prompt injection detected in question",
                "warnings": ["Prompt-injection pattern detected in the question."],
            }
        return {}

    def router(self, st: State) -> State:
        if st.get("route") == "blocked":
            return {}
        with st["trace"].span("router") as sp:
            r = self.llm.complete(ROUTER_SYSTEM, f"QUESTION: {st['question']}", max_tokens=300)
            sp.input_tokens, sp.output_tokens = r.input_tokens, r.output_tokens
            try:
                d = parse_json(r.text)
            except Exception:
                d = {"route": "hybrid", "reason": "router output unparseable; defaulting to hybrid"}
            route = d.get("route") if d.get("route") in ROUTES else "hybrid"
            sp.metadata.update(route=route, reason=d.get("reason"))
        return {
            "route": route,
            "route_reason": d.get("reason", ""),
            "sql_question": d.get("sql_question") or st["question"],
            "doc_question": d.get("doc_question") or st["question"],
        }

    def sql_agent(self, st: State) -> State:
        # The router's sub-question can paraphrase away business terms ("Enterprise accounts" ->
        # "Enterprise plan"), so the SQL agent always sees the user's original wording as well.
        q = st["sql_question"]
        if q.strip() != st["question"].strip():
            q = f"{q}\n(Original user question, use its exact business terms: {st['question']})"
        outcome = self.t2s.run(q, st["trace"])
        warn = [f"SQL blocked by guardrail: {outcome.error}"] if outcome.blocked else []
        return {"sql": outcome, "warnings": warn}

    def rag_agent(self, st: State) -> State:
        with st["trace"].span("rag.retrieve") as sp:
            chunks = self.retriever.retrieve(st["doc_question"], self.s.retrieval_top_k)
            sp.metadata["chunks"] = [c.citation for c in chunks]
        safe, warns = [], []
        for c in chunks:
            if detect_injection(c.chunk.text):
                warns.append(f"Dropped retrieved chunk {c.citation}: contains instruction-like text.")
            else:
                safe.append(c)
        return {"chunks": safe, "warnings": warns}

    def synthesize(self, st: State) -> State:
        sql: SQLOutcome | None = st.get("sql")
        if sql and sql.blocked:
            return {
                "answer": "I can't run that request: it would modify data or expose restricted (PII) "
                "fields, which the assistant is not permitted to do. "
                "I can help with read-only analytics questions instead.",
                "citations": [],
            }
        chunks = st.get("chunks", [])
        docs = "\n".join(
            f"[{c.citation}] ({c.chunk.title} > {c.chunk.section}"
            + (f", p. {c.chunk.page}" if c.chunk.page else "")
            + f")\n{c.chunk.text}"
            for c in chunks
        )
        table = (
            sql.result.to_markdown(max_rows=100)
            if sql and sql.result
            else (f"(query failed: {sql.error})" if sql else "(no SQL)")
        )
        with st["trace"].span("synthesize") as sp:
            r = self.llm.complete(
                SYNTH_SYSTEM,
                SYNTH_USER.format(
                    question=st["question"],
                    sql=(sql.sql if sql else "(none)"),
                    row_count=(sql.result.row_count if sql and sql.result else 0),
                    table=table,
                    documents=docs,
                ),
            )
            sp.input_tokens, sp.output_tokens = r.input_tokens, r.output_tokens
        answer = r.text.strip()
        if not answer:  # never show a blank answer: fall back to the evidence itself
            parts = ["I couldn't write a summary this time, so here is the evidence I retrieved."]
            if sql and sql.result:
                parts.append(sql.result.to_markdown(max_rows=25))
            if chunks:
                parts.append("Relevant policy: " + ", ".join(f"[{c.citation}]" for c in chunks[:3]))
            answer = "\n\n".join(parts)
        return {"answer": answer}

    def review(self, st: State) -> State:
        answer = st.get("answer", "")
        chunks = st.get("chunks", [])
        sql: SQLOutcome | None = st.get("sql")
        with st["trace"].span("review") as sp:
            valid = {c.citation for c in chunks}
            cited = re.findall(r"\[([\w-]+#\d+)\]", answer)
            bad = [c for c in cited if c not in valid]
            for b in bad:
                answer = answer.replace(f"[{b}]", "")
            # numeric grounding: every number in the answer should appear in the context
            context = (
                (sql.result.to_markdown(200) if sql and sql.result else "")
                + " "
                + " ".join(c.chunk.text for c in chunks)
                + " "
                + st["question"]
                + " "
                + ((sql.sql or "") if sql else "")
            )
            norm_ctx = context.replace(",", "")
            nums = {n.replace(",", "") for n in re.findall(r"\d[\d,]*\.?\d*", answer)}
            ungrounded = sorted(n for n in nums if n.rstrip(".") not in norm_ctx and len(n) > 1)
            verdict = {"grounded": True, "issues": []}
            if self.llm.name != "mock" and (chunks or (sql and sql.result)):
                r = self.llm.complete(
                    REVIEW_SYSTEM, REVIEW_USER.format(context=context[:6000], answer=answer), max_tokens=300
                )
                sp.input_tokens, sp.output_tokens = r.input_tokens, r.output_tokens
                try:
                    verdict = parse_json(r.text)
                except Exception:
                    verdict = {"grounded": None, "issues": ["reviewer output unparseable"]}
            answer, pii = mask_pii(answer)
            review = {
                "llm_judge": verdict,
                "invalid_citations_removed": bad,
                "ungrounded_numbers": ungrounded,
                "pii_masked": pii,
                "grounded": bool(verdict.get("grounded", True)) and not ungrounded,
            }
            sp.metadata.update(review)
        return {"answer": answer.strip(), "citations": sorted(set(cited) - set(bad)), "review": review}

    def respond(self, st: State) -> State:
        if st.get("route") == "blocked":
            msg = "I can't help with that request. Please ask a question about Lumora's data or policies."
        else:
            msg = (
                "That's outside what I can help with. I answer questions about Lumora Analytics' customer, "
                "revenue and support data, and its internal policies."
            )
        return {"answer": msg, "citations": [], "review": {"grounded": True}}

    # ------------------------------------------------------------------ wiring
    def _after_router(self, st: State) -> list[str] | str:
        return {"sql": ["sql_agent"], "rag": ["rag_agent"], "hybrid": ["sql_agent", "rag_agent"]}.get(
            st.get("route"), "respond"
        )

    def _build(self):
        g = StateGraph(State)
        for name in ("input_guard", "router", "sql_agent", "rag_agent", "synthesize", "review", "respond"):
            g.add_node(name, getattr(self, name))
        g.add_edge(START, "input_guard")
        g.add_edge("input_guard", "router")
        g.add_conditional_edges("router", self._after_router, ["sql_agent", "rag_agent", "respond"])
        g.add_edge("sql_agent", "synthesize")
        g.add_edge("rag_agent", "synthesize")
        g.add_edge("synthesize", "review")
        g.add_edge("review", END)
        g.add_edge("respond", END)
        return g.compile()

    def ask(self, question: str) -> dict[str, Any]:
        trace = Trace(question=question)
        st = self.graph.invoke({"question": question, "trace": trace, "warnings": []})
        trace.persist(self.s.trace_dir)
        sql: SQLOutcome | None = st.get("sql")
        return {
            "question": question,
            "route": st.get("route"),
            "route_reason": st.get("route_reason"),
            "answer": st.get("answer"),
            "citations": st.get("citations", []),
            "sql": {
                "query": sql.sql,
                "error": sql.error,
                "blocked": sql.blocked,
                "attempts": sql.attempts,
                "columns": sql.result.columns if sql.result else [],
                "rows": sql.result.to_records()[:50] if sql.result else [],
            }
            if sql
            else None,
            "sources": [
                {
                    "chunk_id": c.citation,
                    "title": c.chunk.title,
                    "section": c.chunk.section,
                    "page": c.chunk.page,
                    "source": c.chunk.metadata.get("source"),
                    "score": c.score,
                    "dense_rank": c.dense_rank,
                    "keyword_rank": c.keyword_rank,
                    "text": c.chunk.text,
                }
                for c in st.get("chunks", [])
            ],
            "review": st.get("review", {}),
            "warnings": st.get("warnings", []),
            "trace": trace.to_dict(),
        }

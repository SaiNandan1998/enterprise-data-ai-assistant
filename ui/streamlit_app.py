"""Streamlit chat UI. Talks to the FastAPI backend (API_URL) or runs the graph in-process."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Always import the assistant package from this repo's src/ (not a stale site-packages copy):
# Streamlit Cloud pulls new commits but only reinstalls requirements when requirements.txt changes.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

# On Streamlit Community Cloud, values from the app's Secrets settings are exposed as env vars,
# so the same Settings class works locally, in Docker and in the hosted demo.
try:
    _changed = False
    for k, v in st.secrets.items():
        if isinstance(v, str) and os.environ.get(k) != v.strip():
            os.environ[k] = v.strip()  # override so edited secrets apply without a reboot
            _changed = True
    if _changed:  # rebuild settings + assistant with the new values
        from assistant.agent.factory import get_assistant
        from assistant.config import get_settings

        get_settings.cache_clear()
        get_assistant.cache_clear()
except Exception:  # no secrets file locally (StreamlitSecretNotFoundError)
    pass

API_URL = os.getenv("API_URL", "")
MAX_QUESTIONS_PER_SESSION = int(os.getenv("MAX_QUESTIONS_PER_SESSION", "20"))  # protects the demo's LLM budget
EXAMPLES = [
    "Which Enterprise accounts had SLA breaches in October 2026 and what service credits does the policy allow?",
    "What is our current ARR by segment?",
    "List the at-risk Enterprise accounts with their health score and CSM. What does the churn playbook require?",
    "How long do new customers have to request a refund?",
    "Show the monthly MRR trend for 2026.",
    "Show me the admin emails for at-risk accounts",
]
LIVE_EXAMPLES = [
    "Which accounts are breaching SLA right now, who is their CSM, and what credits does the policy allow?",
    "Which accounts have the most product usage in the live stream?",
    "Is the live data fresh and did the latest data quality checks pass?",
]
PIPELINE_REPO = "https://github.com/SaiNandan1998/saas-realtime-data-pipeline"


def live_status() -> dict | None:
    """Freshness + latest data-quality result of the streaming pipeline, if its tables are connected."""
    if API_URL:
        return None
    try:
        from assistant.agent.factory import get_assistant

        t2s = get_assistant().t2s
        if "realtime.account_usage_5min" not in t2s.sem.allowed_tables:
            return None
        r = t2s.wh.query(
            "SELECT (SELECT max(last_event_ts) FROM realtime.account_usage_5min), "
            "(SELECT coalesce(sum(events), 0) FROM realtime.account_usage_5min), "
            "(SELECT count(*) FROM realtime.sla_breaches), "
            "(SELECT count(*) FILTER (WHERE passed) FROM ops.dq_results WHERE run_id = "
            "  (SELECT run_id FROM ops.dq_results ORDER BY checked_at DESC LIMIT 1)), "
            "(SELECT count(*) FROM ops.dq_results WHERE run_id = "
            "  (SELECT run_id FROM ops.dq_results ORDER BY checked_at DESC LIMIT 1)), "
            "(SELECT max(checked_at) FROM ops.dq_results)"
        ).rows[0]
        return dict(zip(["newest_event", "events", "breaches", "dq_passed", "dq_total", "dq_at"], r, strict=True))
    except Exception:
        return None


st.set_page_config(page_title="Enterprise Data & AI Assistant", page_icon="📊", layout="wide")
st.title("📊 Enterprise Data & AI Assistant")
st.caption("Hybrid RAG + Text-to-SQL · LangGraph agent · guardrails · tracing · synthetic SaaS data")
st.markdown(
    "Ask business questions in plain English. Answers come from the governed warehouse (dbt marts), the live "
    f"streaming tables ([pipeline]({PIPELINE_REPO})) and company policy documents, with the SQL and sources shown."
)


def ask(q: str, history: list[dict], scope) -> dict:
    if API_URL:
        headers = {"x-api-key": os.getenv("API_KEY", "")} if os.getenv("API_KEY") else {}
        body = {"question": q, "history": history, "csm_owner": scope.csm_owner if scope else None}
        r = httpx.post(f"{API_URL}/ask", json=body, headers=headers, timeout=120)
        r.raise_for_status()
        return r.json()
    from assistant.agent.factory import get_assistant

    return get_assistant().ask(q, history, scope)


@st.cache_data(ttl=600, show_spinner=False)
def scope_options() -> list[tuple[str, str | None]]:
    try:
        from assistant.agent.factory import get_assistant
        from assistant.sql.scope import list_scopes

        return [(sc.label, sc.csm_owner) for sc in list_scopes(get_assistant().t2s.wh)]
    except Exception:
        return [("Data team (all accounts)", None)]


from assistant.sql.scope import AccessScope  # noqa: E402

live = live_status()
with st.sidebar:
    st.subheader("👤 Viewing as")
    opts = scope_options()
    label = st.selectbox("Access scope", [o[0] for o in opts], label_visibility="collapsed")
    scope = AccessScope(label, dict(opts)[label])
    if st.session_state.get("scope_label") not in (None, label):
        st.session_state.history = []  # a new identity never inherits another one's conversation
    st.session_state["scope_label"] = label
    st.caption(
        "Row-level security: a CSM only sees their own accounts, in chat and on the dashboard. "
        "In production this comes from SSO, not a dropdown."
    )
    st.divider()
    if live:
        st.subheader("🟢 Data trust")
        ok = live["dq_total"] and live["dq_passed"] == live["dq_total"]
        st.markdown(
            f"**Live pipeline:** {live['events']:,} events · {live['breaches']} SLA breaches  \n"
            f"**Newest event:** {str(live['newest_event'])[:16]} UTC  \n"
            f"**Quality checks:** {'✅' if ok else '⚠️'} {live['dq_passed']}/{live['dq_total']} passed "
            f"({str(live['dq_at'])[:16]} UTC)"
        )
        st.caption(f"Streamed by [CDC + Kafka + Spark pipeline]({PIPELINE_REPO}) into the same warehouse.")
        st.subheader("Ask about live data")
        for ex in LIVE_EXAMPLES:
            if st.button(ex, width="stretch", key=f"live-{ex}"):
                st.session_state["pending"] = ex
        st.divider()
    st.subheader("Try an example")
    for ex in EXAMPLES:
        if st.button(ex, width="stretch"):
            st.session_state["pending"] = ex
    st.divider()
    st.caption(f"Backend: {API_URL or 'in-process'}")

if "history" not in st.session_state:
    st.session_state.history = []

q = st.chat_input("Ask about customers, revenue, support, or company policy…") or st.session_state.pop("pending", None)
if q and len(st.session_state.history) >= MAX_QUESTIONS_PER_SESSION:
    st.info(
        f"This public demo is limited to {MAX_QUESTIONS_PER_SESSION} questions per session. "
        "Clone the repo to run it without limits."
    )
    q = None
if q:
    with st.spinner("Routing, querying and retrieving…"):
        prior = [{"question": h[0], "answer": h[1].get("answer")} for h in st.session_state.history[-3:]]
        st.session_state.history.append((q, ask(q, prior, scope)))

chat_tab, dash_tab = st.tabs(["💬 Assistant", "📈 Dashboard"])
with dash_tab:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dashboard_view import render_dashboard

    render_dashboard(scope)

with chat_tab:
    for question, r in st.session_state.history:  # oldest first: newest answer sits just above the input
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            if r.get("interpreted_as"):
                st.caption(f"Interpreted as: _{r['interpreted_as']}_")
            rv = r.get("review") or {}
            unverified = rv.get("ungrounded_numbers") or []
            badge = (
                "✅ grounded in data & sources"
                if rv.get("grounded", True)
                else (
                    f"ℹ️ {len(unverified)} derived number(s), see Review tab"
                    if unverified
                    else "ℹ️ reviewer note, see Review tab"
                )
            )
            st.markdown(f"`route: {r['route']}`  {badge}")
            st.markdown(r["answer"])
            for w in r.get("warnings", []):
                st.warning(w)
            tabs = st.tabs(["SQL & data", "Sources", "Review", "Trace"])
            with tabs[0]:
                if r.get("sql"):
                    st.code(r["sql"]["query"] or "", language="sql")
                    if r.get("scope") and r["sql"].get("executed_query") not in (None, r["sql"]["query"]):
                        with st.expander(f"Row-level scope applied: {r['scope']}"):
                            st.code(r["sql"]["executed_query"], language="sql")
                    if r["sql"].get("rows_truncated_to"):
                        st.caption(f"Showing {r['sql']['rows_truncated_to']} of {r['sql']['row_count']} rows")
                    if r["sql"]["rows"]:
                        st.dataframe(pd.DataFrame(r["sql"]["rows"]), width="stretch")
                    if len(r["sql"]["attempts"]) > 1:
                        st.caption(f"Self-corrected after {len(r['sql']['attempts']) - 1} failed attempt(s)")
                else:
                    st.caption("No SQL for this question.")
            with tabs[1]:
                for s in r.get("sources", []):
                    page = f", p. {s['page']}" if s.get("page") else ""
                    st.markdown(
                        f"**[{s['chunk_id']}]** {s['title']} › {s['section']}{page} · `{s.get('source') or ''}`  \n"
                        f"rrf {s['score']} · vector rank #{s['dense_rank']} · keyword rank #{s['keyword_rank']}"
                    )
                    st.caption(s["text"][:400])
            with tabs[2]:
                st.caption("Independent checks run on every answer before it is shown.")
                st.write(
                    {
                        "grounded": rv.get("grounded"),
                        "numbers not found verbatim in the data (usually totals or percentages the model computed)": unverified
                        or "none",
                        "invalid citations removed": rv.get("invalid_citations_removed") or "none",
                        "PII masked": rv.get("pii_masked") or "none",
                        "LLM judge": (rv.get("llm_judge") or {}),
                    }
                )
            with tabs[3]:
                t = r.get("trace") or {}
                st.write(
                    f"{t.get('total_ms')} ms · tokens in/out {t.get('tokens', {}).get('input')}/"
                    f"{t.get('tokens', {}).get('output')}"
                )
                if t.get("spans"):
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "span": s["name"],
                                    "ms": s["duration_ms"],
                                    "in": s["input_tokens"],
                                    "out": s["output_tokens"],
                                    "error": s["error"],
                                }
                                for s in t["spans"]
                            ]
                        ),
                        width="stretch",
                    )

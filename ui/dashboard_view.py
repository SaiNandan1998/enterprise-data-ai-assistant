"""Dashboard tab: KPI tiles, MRR by segment with drill-down, MRR trend, with empty states, outlier capping,
freshness and the same row-level scope as the chat. Logic lives in assistant.bi.dashboard (tested)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from assistant.bi.dashboard import Dashboard, Filters, flag_outliers, freshness


@st.cache_data(ttl=60, show_spinner=False)  # shorter than any freshness promise made on the page
def _load(scope_label: str, csm_owner: str | None, segment: tuple, region: tuple, plan: tuple, drill: str | None):
    from assistant.agent.factory import get_assistant
    from assistant.sql.scope import AccessScope

    t2s = get_assistant().t2s
    d = Dashboard(t2s, AccessScope(scope_label, csm_owner))
    f = Filters(list(segment), list(region), list(plan))
    out = {
        "kpis": d.kpis(f),
        "by_segment": d.mrr_by_segment(f),
        "trend": d.mrr_trend(f),
        "drill": d.drilldown(drill, f) if drill else None,
        "checks": d.consistency_check(f),
        "newest": None,
        "loaded_at": pd.Timestamp.now(tz="UTC"),
    }
    if "realtime.account_usage_5min" in t2s.sem.allowed_tables:
        try:
            out["newest"] = t2s.wh.query("SELECT max(last_event_ts) FROM realtime.account_usage_5min").rows[0][0]
        except Exception:
            pass
    return out


@st.cache_data(ttl=600, show_spinner=False)
def _options(scope_label: str, csm_owner: str | None) -> dict:
    from assistant.agent.factory import get_assistant
    from assistant.sql.scope import AccessScope

    return Dashboard(get_assistant().t2s, AccessScope(scope_label, csm_owner)).options()


def render_dashboard(scope) -> None:
    opts = _options(scope.label, scope.csm_owner)
    c1, c2, c3, c4 = st.columns([3, 3, 3, 1])
    seg = c1.multiselect("Segment", opts["segment"], key="f_seg")
    reg = c2.multiselect("Region", opts["region"], key="f_reg")
    plan = c3.multiselect("Plan", opts["current_plan"], key="f_plan")
    if c4.button("↻ Refresh", help="Clear the 60-second cache and re-query"):
        _load.clear()
    drill = st.session_state.get("drill")
    data = _load(scope.label, scope.csm_owner, tuple(seg), tuple(reg), tuple(plan), drill)

    state, text = freshness(data["newest"])
    loaded = data["loaded_at"].strftime("%H:%M:%S UTC")
    (st.warning if state == "stale" else st.caption)(
        f"{text} Dashboard queried at {loaded} (cached up to 60 s). Scope: {scope.label}."
    )

    k = data["kpis"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Active accounts", f"{k['active_accounts']:,}")
    m2.metric("Current MRR", f"${k['mrr']:,.0f}", help="Sum of current_mrr over active accounts (account grain)")
    m3.metric("ARR", f"${k['arr']:,.0f}", help="12 x current MRR")
    m4.metric("At-risk accounts", f"{k['at_risk_accounts']:,}")

    bs = data["by_segment"]
    st.subheader("MRR by segment")
    if bs.is_empty:
        st.info(bs.empty_message)
        return
    df = pd.DataFrame(bs.rows, columns=bs.columns).astype({"mrr": float})
    st.bar_chart(df.set_index("segment")["mrr"])
    pick = st.radio("Drill into a segment", ["(none)"] + df["segment"].tolist(), horizontal=True, key="drill_pick")
    new_drill = None if pick == "(none)" else pick
    if new_drill != drill:
        st.session_state["drill"] = new_drill
        st.rerun()

    if data["drill"] is not None:
        dd = data["drill"]
        st.subheader(f"Accounts in {drill}")
        if dd.is_empty:
            st.info(dd.empty_message)
        else:
            ddf = pd.DataFrame(dd.rows, columns=dd.columns).astype({"mrr": float})
            cap, idx = flag_outliers(ddf["mrr"].tolist())
            if cap is not None:
                st.caption(
                    f"{len(idx)} outlier account(s) above ${cap:,.0f} MRR are capped in the chart so the rest stay "
                    "readable; exact values are in the table."
                )
            chart = ddf.head(25).set_index("account_name")["mrr"]
            st.bar_chart(chart.clip(upper=cap) if cap is not None else chart)
            st.dataframe(ddf, width="stretch", hide_index=True)
            st.caption(f"{len(ddf)} accounts · ${ddf['mrr'].sum():,.0f} MRR, equal to the {drill} tile above.")

    tr = data["trend"]
    st.subheader("MRR trend (last 12 months)")
    if tr.is_empty:
        st.info(tr.empty_message)
    else:
        tdf = pd.DataFrame(tr.rows, columns=tr.columns).astype({"mrr": float}).set_index("month_start")
        st.line_chart(tdf["mrr"])
        st.caption(
            "Monthly MRR counts every account billed in the month (including ones that churned during it), so the "
            "latest month can differ from 'Current MRR', which counts active accounts only."
        )
    if data["checks"]:
        st.error("Consistency check failed: " + "; ".join(data["checks"]))
    else:
        st.caption("✅ Consistency check: drill-downs add up to their tiles and tiles to the KPI.")

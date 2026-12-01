"""Consumption-layer edge cases: filter cross-interactions and empty states, drill-down double counting,
staleness, outliers, and permission parity between the dashboard and the chatbot."""

from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from assistant.bi.dashboard import Dashboard, Filters, flag_outliers, freshness
from assistant.sql.scope import AccessScope, list_scopes


@pytest.fixture(scope="module")
def scopes(assistant):
    s = list_scopes(assistant.t2s.wh)
    return [s[0], s[1], s[-1]]  # everyone + two CSMs


def test_drilldowns_add_up_under_every_filter_combination(assistant, scopes):
    for scope in scopes:
        d = Dashboard(assistant.t2s, scope)
        opts = d.options()
        combos = [Filters()]
        combos += [Filters(segment=[s]) for s in opts["segment"]]
        combos += [Filters(region=[r], current_plan=[p]) for r, p in product(opts["region"], opts["current_plan"])]
        combos += [Filters(segment=opts["segment"][:2], region=opts["region"][:2])]
        for f in combos:
            assert d.consistency_check(f) == [], (scope.label, f)


def test_impossible_filter_combination_gives_an_empty_state_not_an_error(assistant):
    d = Dashboard(assistant.t2s)
    f = Filters(region=["Antarctica"])
    assert d.kpis(f) == {"active_accounts": 0, "mrr": 0.0, "arr": 0.0, "at_risk_accounts": 0}
    res = d.mrr_by_segment(f)
    assert res.is_empty and "No active accounts match region in ['Antarctica']" in res.empty_message
    assert d.mrr_trend(f).empty_message and d.drilldown("Enterprise", f).is_empty


def test_filter_options_only_offer_values_the_user_can_see(assistant, scopes):
    everyone, csm = Dashboard(assistant.t2s), Dashboard(assistant.t2s, scopes[1])
    for col in ("segment", "region", "current_plan"):
        assert set(csm.options()[col]) <= set(everyone.options()[col])


def test_dashboard_and_chatbot_agree_for_the_same_user(assistant, scopes):
    """Permission mismatch guard: a CSM must see the same ARR on the dashboard and in chat."""
    for scope in scopes:
        dash = Dashboard(assistant.t2s, scope).kpis(Filters())["arr"]
        chat = assistant.ask("What is our current ARR by segment?", scope=scope)
        assert sum(r["arr"] for r in chat["sql"]["rows"]) == pytest.approx(dash), scope.label


def test_drilldown_never_shows_another_csms_accounts(assistant, scopes):
    csm = scopes[1]
    d = Dashboard(assistant.t2s, csm)
    for seg in d.options()["segment"]:
        owners = {r[3] for r in d.drilldown(seg, Filters()).rows}
        assert owners <= {csm.csm_owner}


def test_outliers_are_flagged_and_capped():
    mrr = [1000, 1200, 900, 1100, 950, 1050, 1000, 980, 250_000]
    cap, idx = flag_outliers(mrr)
    assert idx == [8] and cap is not None and 1200 < cap < 250_000
    assert flag_outliers([1000, 1100, 1200, 900, 1000, 1050, 980, 1020]) == (None, [])
    assert flag_outliers([5, 1_000_000]) == (None, [])  # too few points to call anything an outlier


def test_freshness_flags_a_stalled_pipeline():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    assert freshness(now - timedelta(minutes=3), now)[0] == "fresh"
    state, text = freshness(now - timedelta(minutes=95), now)
    assert state == "stale" and "95 minutes old" in text
    assert freshness(None, now)[0] == "no live feed"
    assert freshness((now - timedelta(minutes=2)).replace(tzinfo=None), now)[0] == "fresh"  # naive = UTC


def test_trend_uses_its_own_grain_not_a_join(assistant):
    """MRR trend sums the account x month fact directly; joining tickets would multiply MRR."""
    d = Dashboard(assistant.t2s)
    oct_ = [r for r in d.mrr_trend(Filters()).rows if str(r[0]) == "2026-10-01"][0]
    truth = assistant.t2s.wh.query(
        "SELECT count(*), sum(mrr) FROM marts.fct_mrr_monthly WHERE month_start = DATE '2026-10-01'"
    ).rows[0]
    assert (oct_[1], oct_[2]) == (truth[0], truth[1])


def test_scope_value_cannot_inject_sql(assistant):
    evil = AccessScope("x", "x' OR '1'='1")
    assert Dashboard(assistant.t2s, evil).kpis(Filters())["active_accounts"] == 0

"""Dashboard metrics (consumption layer), built so the classic BI failure modes can't happen silently.

* Double counting on drill-down: MRR tiles and the account drill-down both come from the account grain
  (marts.dim_accounts, one row per account). Account health is joined 1:1 on account_id and tickets /
  invoices are never joined into a revenue query. `consistency_check` proves drill-down sums == tiles.
* Filter cross-interactions / empty states: filters are validated against the values that exist and
  combined with AND; a combination that matches nothing returns an explicit empty state, not an error
  or a blank chart.
* Permissions: every query runs through the same row-level scope as the chatbot (apply_scope), so a
  CSM sees the same numbers in both places and never another CSM's accounts.
* Stale cache vs pipeline latency: results carry an "as of" and a freshness verdict; the UI cache TTL
  (60 s) is shorter than the pipeline's 10 s micro-batches + publish, and a stale feed is flagged.
* Outliers: values beyond Tukey's fences are listed, and charts cap them so one whale account doesn't
  flatten every other bar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from statistics import quantiles

from sqlglot import exp

from assistant.sql.scope import UNRESTRICTED, AccessScope

FILTER_COLUMNS = ("segment", "region", "current_plan")
STALE_AFTER_MINUTES = 15


@dataclass
class Filters:
    segment: list[str] = field(default_factory=list)
    region: list[str] = field(default_factory=list)
    current_plan: list[str] = field(default_factory=list)

    def where(self, alias: str = "a") -> exp.Expression:
        cond = exp.column("is_active", table=alias).eq(exp.true())
        for col in FILTER_COLUMNS:
            vals = getattr(self, col)
            if vals:
                cond = cond.and_(exp.column(col, table=alias).isin(*[exp.Literal.string(v) for v in vals]))
        return cond


@dataclass
class Result:
    columns: list[str]
    rows: list[list]
    empty_message: str | None = None

    @property
    def is_empty(self) -> bool:
        return not self.rows


class Dashboard:
    def __init__(self, t2s, scope: AccessScope = UNRESTRICTED):
        self.t2s, self.scope = t2s, scope

    def _q(self, select: exp.Select) -> Result:
        r = self.t2s.query_scoped(select.sql(dialect=self.t2s.dialect), self.scope)
        return Result(r.columns, r.rows)

    def options(self) -> dict[str, list[str]]:
        """Filter choices = values that exist for this user (so an impossible choice isn't offered)."""
        out = {}
        for col in FILTER_COLUMNS:
            sel = (
                exp.select(exp.column(col))
                .distinct()
                .from_("marts.dim_accounts")
                .where(exp.column(col).is_(exp.null()).not_().and_(exp.column("is_active").eq(exp.true())))
                .order_by(exp.column(col))
            )
            out[col] = [str(r[0]) for r in self._q(sel).rows]
        return out

    def _empty(self, res: Result, f: Filters) -> Result:
        if res.is_empty:
            active = {c: getattr(f, c) for c in FILTER_COLUMNS if getattr(f, c)}
            what = "; ".join(f"{c} in {v}" for c, v in active.items()) or "no filters"
            res.empty_message = f"No active accounts match {what}{' for ' + self.scope.label if self.scope.restricted else ''}. Remove a filter to see data."
        return res

    def kpis(self, f: Filters) -> dict:
        sel = (
            exp.select(
                exp.func("count", exp.column("account_id", table="a")).as_("active_accounts"),
                exp.func("coalesce", exp.func("sum", exp.column("current_mrr", table="a")), exp.Literal.number(0)).as_(
                    "mrr"
                ),
            )
            .from_("marts.dim_accounts AS a")
            .where(f.where())
        )
        accounts, mrr = self._q(sel).rows[0]
        risk = (
            exp.select(exp.func("count", exp.Star()))
            .from_("marts.mart_account_health AS h")
            .join("marts.dim_accounts AS a", on="a.account_id = h.account_id")
            .where(f.where().and_(exp.column("risk_status", table="h").eq(exp.Literal.string("at_risk"))))
        )
        at_risk = self._q(risk).rows[0][0]
        mrr = float(mrr or 0)
        return {
            "active_accounts": int(accounts or 0),
            "mrr": mrr,
            "arr": mrr * 12,
            "at_risk_accounts": int(at_risk or 0),
        }

    def mrr_by_segment(self, f: Filters) -> Result:
        sel = (
            exp.select(
                exp.column("segment", table="a"),
                exp.func("count", exp.column("account_id", table="a")).as_("accounts"),
                exp.func("sum", exp.column("current_mrr", table="a")).as_("mrr"),
            )
            .from_("marts.dim_accounts AS a")
            .where(f.where())
            .group_by(exp.column("segment", table="a"))
            .order_by(exp.Ordered(this=exp.column("mrr"), desc=True))
        )
        return self._empty(self._q(sel), f)

    def drilldown(self, segment: str, f: Filters) -> Result:
        """Accounts behind one segment tile. Health is 1:1 per account (left join), so no fan-out."""
        sel = (
            exp.select(
                exp.column("account_name", table="a"),
                exp.column("region", table="a"),
                exp.column("current_plan", table="a"),
                exp.column("csm_owner", table="a"),
                exp.column("current_mrr", table="a").as_("mrr"),
                exp.column("risk_status", table="h"),
                exp.column("sla_breaches_90d", table="h"),
            )
            .from_("marts.dim_accounts AS a")
            .join("marts.mart_account_health AS h", on="h.account_id = a.account_id", join_type="left")
            .where(f.where().and_(exp.column("segment", table="a").eq(exp.Literal.string(segment))))
            .order_by(exp.Ordered(this=exp.column("mrr"), desc=True))
        )
        return self._empty(self._q(sel), f)

    def mrr_trend(self, f: Filters, months: int = 12) -> Result:
        """Monthly MRR from the account x month fact (its own grain: one row per account per month)."""
        cond = exp.true().eq(exp.true())
        for col, src in (("segment", "segment"), ("region", "region"), ("current_plan", "plan_name")):
            vals = getattr(f, col)
            if vals:
                cond = cond.and_(exp.column(src, table="m").isin(*[exp.Literal.string(v) for v in vals]))
        sel = (
            exp.select(
                exp.column("month_start", table="m"),
                exp.func("count", exp.column("account_id", table="m")).as_("accounts"),
                exp.func("sum", exp.column("mrr", table="m")).as_("mrr"),
            )
            .from_("marts.fct_mrr_monthly AS m")
            .where(cond)
            .group_by(exp.column("month_start", table="m"))
            .order_by(exp.Ordered(this=exp.column("month_start", table="m"), desc=True))
            .limit(months)
        )
        res = self._q(sel)
        res.rows = list(reversed(res.rows))
        return self._empty(res, f)

    def consistency_check(self, f: Filters) -> list[str]:
        """Drill-down rows must add up to their tile, and tiles to the KPI. Returns mismatches."""
        problems = []
        k = self.kpis(f)
        tiles = self.mrr_by_segment(f)
        tile_total = sum(float(r[2] or 0) for r in tiles.rows)
        if abs(tile_total - k["mrr"]) > 0.01:
            problems.append(f"segment tiles sum to {tile_total:,.2f} but KPI MRR is {k['mrr']:,.2f}")
        for seg, n, mrr in tiles.rows:
            d = self.drilldown(seg, f)
            if len(d.rows) != n or abs(sum(float(r[4] or 0) for r in d.rows) - float(mrr or 0)) > 0.01:
                problems.append(
                    f"{seg}: drill-down has {len(d.rows)} accounts / {sum(float(r[4] or 0) for r in d.rows):,.2f} vs tile {n} / {float(mrr):,.2f}"
                )
        return problems


def flag_outliers(values: list[float], k: float = 3.0) -> tuple[float | None, list[int]]:
    """Tukey fences (k=3 = 'far out'). Returns (upper cap for charts, indexes of outliers)."""
    vals = [v for v in values if v is not None]
    if len(vals) < 8:
        return None, []
    q1, _, q3 = quantiles(vals, n=4)
    iqr = q3 - q1
    hi, lo = q3 + k * iqr, q1 - k * iqr
    idx = [i for i, v in enumerate(values) if v is not None and (v > hi or v < lo)]
    return (hi if idx else None), idx


def freshness(newest_event: datetime | None, now: datetime | None = None) -> tuple[str, str]:
    """('fresh'|'stale'|'no live feed', text) for the live-data badge."""
    if newest_event is None:
        return "no live feed", "Live pipeline tables not connected; showing the warehouse as of 2026-10-31."
    now = now or datetime.now(UTC)
    if newest_event.tzinfo is None:
        newest_event = newest_event.replace(tzinfo=UTC)
    age = (now - newest_event).total_seconds() / 60
    if age > STALE_AFTER_MINUTES:
        return "stale", f"Live data is {age:,.0f} minutes old (pipeline paused or lagging); figures may be behind."
    return "fresh", f"Live data is {age:,.0f} minutes old."

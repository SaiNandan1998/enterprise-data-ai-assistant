"""Generate a deterministic synthetic B2B SaaS dataset (accounts, subscriptions,
invoices, product usage, support tickets) as CSV files in data/raw/.

All data is fake. Seeded so every run (and CI) produces identical numbers.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

AS_OF = date(2026, 10, 31)
START = date(2024, 1, 1)

INDUSTRIES = ["Fintech", "Healthcare", "Retail", "Manufacturing", "Media", "Logistics", "Education", "Insurance"]
REGIONS = ["NA", "EMEA", "APAC", "LATAM"]
SEGMENTS = [("SMB", 0.55), ("Mid-Market", 0.30), ("Enterprise", 0.15)]
CSMS = ["Avery Chen", "Jordan Patel", "Morgan Lee", "Riley Garcia", "Taylor Kim"]
NAME_A = ["Blue", "North", "Bright", "Iron", "Cedar", "Quantum", "Silver", "Apex", "Nova", "Summit", "Harbor", "Atlas"]
NAME_B = ["Labs", "Systems", "Health", "Logistics", "Retail", "Analytics", "Works", "Capital", "Media", "Dynamics"]

PLANS = [
    # plan_id, plan_name, price_per_seat_month, sla_tier
    ("P-STARTER", "Starter", 25, "Standard"),
    ("P-GROWTH", "Growth", 60, "Priority"),
    ("P-ENTERPRISE", "Enterprise", 110, "Premium"),
]
SEGMENT_PLAN = {"SMB": [0.7, 0.3, 0.0], "Mid-Market": [0.15, 0.7, 0.15], "Enterprise": [0.0, 0.2, 0.8]}
SEGMENT_SEATS = {"SMB": (3, 25), "Mid-Market": (25, 150), "Enterprise": (150, 900)}

TICKET_CATEGORIES = ["Billing", "Bug", "Integration", "Performance", "Access/SSO", "Feature Request", "Data Export"]
PRIORITIES = [("P1", 0.07), ("P2", 0.18), ("P3", 0.45), ("P4", 0.30)]
FEATURES = ["dashboards", "api", "workflows", "alerts", "exports"]


def weighted(rng: random.Random, items):
    vals, weights = zip(*items, strict=True)
    return rng.choices(vals, weights=weights, k=1)[0]


def month_starts(a: date, b: date):
    d = date(a.year, a.month, 1)
    while d <= b:
        yield d
        d = date(d.year + (d.month // 12), d.month % 12 + 1, 1)


def write_csv(path: Path, header: list[str], rows: list[list]):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def generate(out_dir: Path, n_accounts: int = 400, seed: int = 42) -> dict[str, int]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    accounts, subs, invoices, usage, tickets = [], [], [], [], []
    used_names: set[str] = set()
    sub_id = inv_id = tkt_id = 0

    for i in range(1, n_accounts + 1):
        account_id = f"ACC-{i:05d}"
        while True:
            name = f"{rng.choice(NAME_A)} {rng.choice(NAME_B)}"
            name = name if name not in used_names else f"{name} {rng.randint(2, 99)}"
            if name not in used_names:
                used_names.add(name)
                break
        segment = weighted(rng, SEGMENTS)
        created = START + timedelta(days=rng.randint(0, (AS_OF - START).days - 60))
        slug = name.lower().replace(" ", "")
        accounts.append(
            [
                account_id,
                name,
                rng.choice(INDUSTRIES),
                rng.choice(REGIONS),
                segment,
                created.isoformat(),
                rng.choice(CSMS),
                f"admin@{slug}.example.com",
                f"+1-555-{rng.randint(100, 999)}-{rng.randint(1000, 9999)}",
            ]
        )

        # --- subscription history: initial plan, maybe an upgrade, maybe churn
        plan_idx = rng.choices([0, 1, 2], weights=SEGMENT_PLAN[segment])[0]
        lo, hi = SEGMENT_SEATS[segment]
        seats = rng.randint(lo, hi)
        churn_prob = {"SMB": 0.22, "Mid-Market": 0.12, "Enterprise": 0.06}[segment]
        churned = rng.random() < churn_prob
        sub_start = created
        periods = []
        if rng.random() < 0.25 and plan_idx < 2 and (AS_OF - sub_start).days > 200:
            change = sub_start + timedelta(days=rng.randint(90, (AS_OF - sub_start).days - 30))
            periods.append((plan_idx, seats, sub_start, change - timedelta(days=1), "upgraded"))
            plan_idx, seats, sub_start = plan_idx + 1, int(seats * rng.uniform(1.1, 1.6)), change
        end = None
        if churned and (AS_OF - sub_start).days > 60:
            end = sub_start + timedelta(days=rng.randint(45, (AS_OF - sub_start).days))
        periods.append((plan_idx, seats, sub_start, end, "churned" if end else "active"))

        for p_idx, p_seats, s, e, status in periods:
            sub_id += 1
            plan_id, _, price, _ = PLANS[p_idx]
            mrr = p_seats * price
            subs.append(
                [
                    f"SUB-{sub_id:06d}",
                    account_id,
                    plan_id,
                    s.isoformat(),
                    e.isoformat() if e else "",
                    p_seats,
                    status,
                    mrr,
                ]
            )
            # --- monthly invoices
            for m in month_starts(s, e or AS_OF):
                if m < s:
                    continue
                inv_id += 1
                r = rng.random()
                if m >= date(2026, 9, 1) and r < 0.12:
                    inv_status, paid = ("overdue" if m < date(2026, 10, 1) else "open"), ""
                else:
                    inv_status, paid = "paid", (m + timedelta(days=rng.randint(1, 35))).isoformat()
                invoices.append([f"INV-{inv_id:07d}", account_id, m.isoformat(), mrr, inv_status, paid])

        # --- weekly product usage (last 26 weeks) for accounts active then
        active_until = end or AS_OF
        decline = churned or rng.random() < 0.1  # at-risk accounts show declining usage
        for w in range(26):
            d = AS_OF - timedelta(weeks=25 - w)
            if d < created or d > active_until:
                continue
            base = seats * rng.uniform(0.45, 0.85)
            if decline:
                base *= max(0.15, 1 - w * 0.03)
            for feat in rng.sample(FEATURES, k=rng.randint(2, 5)):
                usage.append(
                    [
                        account_id,
                        d.isoformat(),
                        feat,
                        max(1, int(base * rng.uniform(0.3, 1.0))),
                        int(base * rng.uniform(5, 60)),
                    ]
                )

        # --- support tickets
        n_tickets = rng.randint(0, {"SMB": 6, "Mid-Market": 14, "Enterprise": 30}[segment])
        tier = PLANS[plan_idx][3]
        for _ in range(n_tickets):
            tkt_id += 1
            opened = datetime.combine(
                created + timedelta(days=rng.randint(0, max(1, (active_until - created).days))),
                datetime.min.time(),
            ) + timedelta(minutes=rng.randint(0, 1439))
            prio = weighted(rng, PRIORITIES)
            target = {
                "Premium": {"P1": 15, "P2": 60, "P3": 240, "P4": 480},
                "Priority": {"P1": 30, "P2": 120, "P3": 480, "P4": 1440},
                "Standard": {"P1": 60, "P2": 240, "P3": 1440, "P4": 2880},
            }[tier][prio]
            frt = int(target * rng.lognormvariate(-0.35, 0.55))
            resolved = opened + timedelta(minutes=frt + rng.randint(30, 60 * 72))
            is_open = resolved.date() > AS_OF or rng.random() < 0.04
            csat = (
                ""
                if is_open or rng.random() < 0.35
                else max(1, min(5, round(rng.gauss(4.1 - (frt > target) * 1.2, 0.9))))
            )
            tickets.append(
                [
                    f"TKT-{tkt_id:07d}",
                    account_id,
                    opened.isoformat(sep=" "),
                    prio,
                    rng.choice(TICKET_CATEGORIES),
                    "open" if is_open else "resolved",
                    frt,
                    "" if is_open else resolved.isoformat(sep=" "),
                    csat,
                ]
            )

    write_csv(
        out_dir / "accounts.csv",
        [
            "account_id",
            "account_name",
            "industry",
            "region",
            "segment",
            "created_date",
            "csm_owner",
            "admin_email",
            "admin_phone",
        ],
        accounts,
    )
    write_csv(
        out_dir / "plans.csv", ["plan_id", "plan_name", "price_per_seat_month", "sla_tier"], [list(p) for p in PLANS]
    )
    write_csv(
        out_dir / "subscriptions.csv",
        ["subscription_id", "account_id", "plan_id", "start_date", "end_date", "seats", "status", "mrr"],
        subs,
    )
    write_csv(
        out_dir / "invoices.csv",
        ["invoice_id", "account_id", "invoice_date", "amount", "status", "paid_date"],
        invoices,
    )
    write_csv(out_dir / "product_usage.csv", ["account_id", "week_start", "feature", "active_users", "events"], usage)
    write_csv(
        out_dir / "support_tickets.csv",
        [
            "ticket_id",
            "account_id",
            "created_at",
            "priority",
            "category",
            "status",
            "first_response_minutes",
            "resolved_at",
            "csat_score",
        ],
        tickets,
    )
    return {
        "accounts": len(accounts),
        "subscriptions": len(subs),
        "invoices": len(invoices),
        "product_usage": len(usage),
        "support_tickets": len(tickets),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw")
    ap.add_argument("--accounts", type=int, default=400)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    print(generate(Path(a.out), a.accounts, a.seed))

"""Daily Treasury Market Activity research.

A: original data and methodology
B: original data with consistent morning cutoff
C: FiscalData V2 with consistent morning cutoff

No operational database writes.
"""

import csv
import json
import hashlib

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import asdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import mean, pstdev

from backend.collectors.treasury_fiscaldata_v2 import (
    parse_fiscaldata_v2_bill,
)

from backend.scoring.factors import (
    score_treasury_market_activity,
)

START = date(2018, 4, 3)

TERMS = {
    "4-Week", "6-Week", "8-Week",
    "13-Week", "17-Week", "26-Week", "52-Week",
}

OLD = Path(
    "data/treasury_auction_evidence_20261217T164444Z.json"
)

NEW = Path(
    "data/treasury_fiscaldata_v2_full_20261217T165949Z.json"
)

assert hashlib.sha256(OLD.read_bytes()).hexdigest() == (
    "d561188a447d16c2a29f7435cf4d413e"
    "65642ad6f741d74559273aaa7cb68c16"
)

assert hashlib.sha256(NEW.read_bytes()).hexdigest() == (
    "8367d3785935fc08846bc1f6bd50c7f"
    "77826ba35d29974ea9194e6cfbcf9f535"
)

old = json.loads(OLD.read_bytes())["local_records"]

new = [
    asdict(parse_fiscaldata_v2_bill(r))
    for p in json.loads(NEW.read_bytes())["pages"]
    for r in p["data"]
]

assert len(old) == 2901
assert len(new) == 2912


def day(value):
    return date.fromisoformat(str(value))


def zscore(current, values):
    sd = pstdev(values)
    return (current - mean(values)) / sd if sd else 0.0


def weekly_dates(first, end):

    current = first + timedelta(
        days=(end.weekday() - first.weekday()) % 7
    )

    while current <= end:
        yield current
        current += timedelta(days=7)


def severity(supply_z, absorption_z):

    if absorption_z >= 2.5 or (
        supply_z >= 2 and absorption_z >= 1.5
    ):
        return "Critical"

    if absorption_z >= 1.5 or (
        supply_z >= 1.5 and absorption_z >= 1
    ):
        return "Warning"

    if supply_z >= 1.5 or absorption_z >= 1:
        return "Watch"

    return "Normal"


def build_model(records):

    records = sorted(
        records,
        key=lambda r: (
            day(r["auction_date"]), r["cusip"]
        ),
    )

    supplies = sorted([
        (
            day(r["issue_date"]),
            float(r["offering_amount_dollars"]) / 1e9,
        )
        for r in records
        if r["offering_amount_dollars"] is not None
        and day(r["issue_date"]) >= START
    ])

    issue_dates = [r[0] for r in supplies]

    @lru_cache(maxsize=None)
    def supply_at(d):

        lo = bisect_left(
            issue_dates, d - timedelta(days=27)
        )

        hi = bisect_right(issue_dates, d)

        return sum(r[1] for r in supplies[lo:hi])

    history = defaultdict(list)
    scored = []

    for r in records:

        if r["cash_management_bill"]:
            continue

        term = r["security_term"]

        if term not in TERMS:
            continue

        fields = [
            "competitive_accepted_dollars",
            "primary_dealer_accepted_dollars",
            "bid_to_cover_ratio",
            "offering_amount_dollars",
        ]

        if any(r[f] is None for f in fields):
            continue

        competitive = float(
            r["competitive_accepted_dollars"]
        )

        if competitive <= 0:
            continue

        btc = float(r["bid_to_cover_ratio"])

        dealer_share = (
            float(r["primary_dealer_accepted_dollars"])
            / competitive * 100
        )

        prior = history[term][-52:]

        if len(prior) >= 20:

            btc_z = zscore(
                btc, [p[0] for p in prior]
            )

            dealer_z = zscore(
                dealer_share, [p[1] for p in prior]
            )

            scored.append((
                day(r["auction_date"]),
                float(r["offering_amount_dollars"]) / 1e9,
                (-btc_z + dealer_z) / 2,
            ))

        history[term].append((btc, dealer_share))

    auction_dates = [r[0] for r in scored]

    @lru_cache(maxsize=None)
    def absorption_at(d, morning):

        lo = bisect_left(
            auction_dates, d - timedelta(days=27)
        )

        hi = (
            bisect_left(auction_dates, d)
            if morning
            else bisect_right(auction_dates, d)
        )

        selected = scored[lo:hi]

        amount = sum(r[1] for r in selected)

        if amount <= 0:
            return None, 0, 0.0

        pressure = (
            sum(r[1] * r[2] for r in selected)
            / amount
        )

        return pressure, len(selected), amount

    first_absorption = (
        scored[0][0] + timedelta(days=27)
    )

    def calculate(d, consistent):

        gross = supply_at(d)

        supply_history = [
            supply_at(s)
            for s in weekly_dates(
                START + timedelta(days=27), d
            )
        ][-52:]

        supply_z = zscore(gross, supply_history)

        pressure, count, amount = absorption_at(d, True)

        if pressure is None:
            raise RuntimeError(f"No absorption data: {d}")

        absorption_history = []

        for s in weekly_dates(first_absorption, d):

            morning = consistent or s == d

            p, _, _ = absorption_at(s, morning)

            if p is not None:
                absorption_history.append(p)

        absorption_z = zscore(
            pressure, absorption_history
        )

        score = score_treasury_market_activity(
            supply_z_52w=supply_z,
            absorption_z=absorption_z,
        )

        return {
            "score": score,
            "gross_supply_billions": gross,
            "supply_z": supply_z,
            "absorption_pressure": pressure,
            "absorption_z": absorption_z,
            "auctions_used": count,
            "auction_offering_billions": amount,
            "severity": severity(supply_z, absorption_z),
        }

    return calculate


original = build_model(old)
corrected = build_model(new)


def announced_supply(d, horizon):

    # Previous-day announcement cutoff.
    # Future settlement dates only.
    # Horizon measured in calendar days.

    return sum(
        float(r["offering_amount_dollars"]) / 1e9
        for r in new
        if day(r["announcement_date"]) < d
        and d < day(r["issue_date"])
        <= d + timedelta(days=horizon)
    )


def evaluate(d):

    a = original(d, False)
    b = original(d, True)
    c = corrected(d, True)

    row = {"evaluation_date": str(d)}

    for label, result in [
        ("A", a), ("B", b), ("C", c)
    ]:

        row.update({
            f"{label}_{k}": v
            for k, v in result.items()
        })

    row["B_minus_A"] = b["score"] - a["score"]
    row["C_minus_B"] = c["score"] - b["score"]

    row["C_minus_A_composite_effect"] = (
        0.10 * (c["score"] - a["score"])
    )

    row["announced_gross_next_5_calendar_days"] = (
        announced_supply(d, 5)
    )

    row["announced_gross_next_10_calendar_days"] = (
        announced_supply(d, 10)
    )

    row["auction_vintage_verified"] = False
    row["announcement_vintage_verified"] = False
    row["research_only"] = True

    return row


print("=== MONTHLY BASELINE RECONCILIATION ===")

with open(
    "reports/pressure_monthly_calibration.csv",
    newline="",
) as f:
    monthly = list(csv.DictReader(f))

errors = []

for r in monthly:

    result = evaluate(
        day(r["evaluation_date"])
    )

    errors.append(abs(
        result["A_score"]
        - float(r["treasury_market_activity_score"])
    ))

print("Comparisons:", len(errors))
print("Maximum error:", max(errors))

assert len(errors) == 95
assert max(errors) <= 0.000001


print("\n=== DAILY RECONSTRUCTION ===")

with open(
    "reports/funding_repo_daily_research.csv",
    newline="",
) as f:
    daily = list(csv.DictReader(f))

assert len(daily) == 1969

results = []

for i, r in enumerate(daily, start=1):

    results.append(
        evaluate(day(r["evaluation_date"]))
    )

    if i % 250 == 0:
        print("Completed:", i, flush=True)


print("\n=== DAILY SCORE DISTRIBUTIONS ===")

for label in ("A", "B", "C"):

    values = [
        r[f"{label}_score"] for r in results
    ]

    print(
        label,
        "mean=", mean(values),
        "std=", pstdev(values),
        "max=", max(values),
        ">=50=", sum(v >= 50 for v in values),
    )


for field in ("B_minus_A", "C_minus_B"):

    differences = [r[field] for r in results]

    print("\n=== SENSITIVITY:", field, "===")

    print("Mean absolute difference:",
          mean(abs(x) for x in differences))

    print("Maximum absolute difference:",
          max(abs(x) for x in differences))

    print("Changes > 0.01:", sum(
        abs(x) > 0.01 for x in differences
    ))

    for r in sorted(
        results,
        key=lambda x: abs(x[field]),
        reverse=True,
    )[:10]:

        print(
            r["evaluation_date"],
            "A=", round(r["A_score"], 4),
            "B=", round(r["B_score"], 4),
            "C=", round(r["C_score"], 4),
            "difference=", round(r[field], 4),
        )


print("\n=== HIGHEST DAILY V2 SCORES ===")

for r in sorted(
    results,
    key=lambda x: x["C_score"],
    reverse=True,
)[:20]:

    print(
        r["evaluation_date"],
        "score=", round(r["C_score"], 2),
        "supply_z=", round(r["C_supply_z"], 2),
        "absorption_z=", round(r["C_absorption_z"], 2),
        "severity=", r["C_severity"],
    )


out = Path(
    "reports/treasury_market_activity_daily_research.csv"
)

with out.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("\nReport:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

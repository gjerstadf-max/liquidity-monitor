"""Independent Treasury Market Activity research reconstruction."""

import csv
import sqlite3
import hashlib

from pathlib import Path
from collections import defaultdict, Counter
from datetime import date, timedelta
from statistics import mean, pstdev

from backend.scoring.factors import (
    score_treasury_market_activity,
)

START = date(2018, 4, 3)

TERMS = {
    "4-Week", "6-Week", "8-Week",
    "13-Week", "17-Week", "26-Week", "52-Week",
}

db = Path("data/liquidity.db").resolve()

with sqlite3.connect(
    db.as_uri() + "?mode=ro",
    uri=True,
) as conn:

    conn.execute("PRAGMA query_only = ON")
    conn.row_factory = sqlite3.Row

    rows = [
        dict(r) for r in conn.execute("""
            SELECT *
            FROM treasury_auctions
            ORDER BY auction_date, id
        """)
    ]

assert rows

print("=== AUCTION COVERAGE ===")
print("Records:", len(rows))
print("Security types:", Counter(
    r["security_type"] for r in rows
))
print("Terms:", Counter(
    r["security_term"] for r in rows
))
print("CMB flags:", Counter(
    r["cash_management_bill"] for r in rows
))

print("\n=== DATE AND FIELD VALIDATION ===")

date_errors = []

for r in rows:
    if not (
        r["announcement_date"]
        <= r["auction_date"]
        <= r["issue_date"]
        < r["maturity_date"]
    ):
        date_errors.append(
            (r["cusip"], r["auction_date"])
        )

print("Date sequence exceptions:", date_errors)

for field in [
    "offering_amount_dollars",
    "bid_to_cover_ratio",
    "competitive_accepted_dollars",
    "primary_dealer_accepted_dollars",
    "estimated_public_maturing_dollars",
]:
    print(field, "missing=", sum(
        r[field] is None for r in rows
    ))

print("\n=== DUPLICATE SAME-TENOR AUCTIONS ===")

same_day = Counter(
    (r["auction_date"], r["security_term"])
    for r in rows
    if r["cash_management_bill"] == 0
    and r["security_term"] in TERMS
)

print([
    (key, n) for key, n in same_day.items()
    if n > 1
])

print("\n=== MATURITY FIELD GROUPING ===")

maturing = defaultdict(list)

for r in rows:
    if r["estimated_public_maturing_dollars"] is not None:
        maturing[r["issue_date"]].append(
            r["estimated_public_maturing_dollars"]
        )

print("Issue dates with repeated maturity values:", sum(
    len(v) > 1 and len(set(v)) == 1
    for v in maturing.values()
))

print("Issue dates with different maturity values:", sum(
    len(set(v)) > 1 for v in maturing.values()
))


def zscore(current, values):

    sd = pstdev(values)

    return (
        (current - mean(values)) / sd
        if sd else 0.0
    )


# Reconstruct gross supply using existing rules.

supply_records = sorted([
    (
        date.fromisoformat(r["issue_date"]),
        float(r["offering_amount_dollars"]) / 1e9,
        bool(r["cash_management_bill"]),
    )
    for r in rows
    if r["offering_amount_dollars"] is not None
    and date.fromisoformat(r["issue_date"]) >= START
], key=lambda x: x[0])


def rolling_supply(day):

    start = day - timedelta(days=27)

    return sum(
        amount
        for issue, amount, _ in supply_records
        if start <= issue <= day
    )


def weekly_dates(first, day):

    offset = (day.weekday() - first.weekday()) % 7
    current = first + timedelta(days=offset)

    while current <= day:

        yield current
        current += timedelta(days=7)


def supply_statistics(day):

    first = START + timedelta(days=27)

    values = [
        rolling_supply(d)
        for d in weekly_dates(first, day)
    ]

    if not values:
        raise RuntimeError("No supply history")

    trailing = values[-52:]

    return values[-1], zscore(
        values[-1], trailing
    ), len(trailing)


# Score auctions against prior auctions of the same tenor.

history_by_term = defaultdict(list)
scored = []

for r in rows:

    if r["cash_management_bill"] != 0:
        continue

    term = r["security_term"]

    if term not in TERMS:
        continue

    fields = [
        "bid_to_cover_ratio",
        "competitive_accepted_dollars",
        "primary_dealer_accepted_dollars",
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

    dealer = (
        float(r["primary_dealer_accepted_dollars"])
        / competitive * 100
    )

    offering = float(
        r["offering_amount_dollars"]
    ) / 1e9

    prior = history_by_term[term][-52:]

    if len(prior) >= 20:

        btc_z = zscore(
            btc, [x[0] for x in prior]
        )

        dealer_z = zscore(
            dealer, [x[1] for x in prior]
        )

        pressure = (-btc_z + dealer_z) / 2

        scored.append((
            date.fromisoformat(r["auction_date"]),
            offering,
            pressure,
            term,
        ))

    history_by_term[term].append((btc, dealer))

print("\n=== SCORED AUCTIONS ===")
print("Total:", len(scored))
print("First:", scored[0][0])
print("By tenor:", Counter(
    r[3] for r in scored
))


def absorption_as_of(day, cutoff):

    start = day - timedelta(days=27)

    selected = [
        (amount, pressure)
        for auction_day, amount, pressure, _ in scored
        if start <= auction_day <= min(day, cutoff)
    ]

    total = sum(a for a, _ in selected)

    if total <= 0:
        return None, 0, 0.0

    return (
        sum(a * p for a, p in selected) / total,
        len(selected),
        total,
    )


def absorption_statistics(day, consistent):

    cutoff = day - timedelta(days=1)

    current, count, amount = absorption_as_of(
        day, cutoff
    )

    if current is None:
        raise RuntimeError("No scored auction history")

    first = scored[0][0] + timedelta(days=27)

    values = []

    for d in weekly_dates(first, day):

        historical_cutoff = (
            d - timedelta(days=1)
            if consistent
            else cutoff
        )

        pressure, _, _ = absorption_as_of(
            d, historical_cutoff
        )

        if pressure is not None:
            values.append(pressure)

    return (
        current,
        zscore(current, values),
        count,
        amount,
        len(values),
    )


with open(
    "reports/pressure_monthly_calibration.csv",
    newline="",
) as f:

    baseline = list(csv.DictReader(f))

assert len(baseline) == 95

results = []

for r in baseline:

    day = date.fromisoformat(r["evaluation_date"])

    gross, supply_z, supply_n = supply_statistics(day)

    pressure, a_z, count, amount, n_a = (
        absorption_statistics(day, consistent=False)
    )

    _, b_z, _, _, n_b = absorption_statistics(
        day, consistent=True
    )

    a = score_treasury_market_activity(
        supply_z_52w=supply_z,
        absorption_z=a_z,
    )

    b = score_treasury_market_activity(
        supply_z_52w=supply_z,
        absorption_z=b_z,
    )

    saved = r["treasury_market_activity_score"]

    saved = float(saved) if saved else None

    results.append({
        "evaluation_date": str(day),
        "saved_score": saved,
        "A_score": a,
        "B_score": b,
        "A_baseline_difference": (
            a - saved if saved is not None else None
        ),
        "B_minus_A": b - a,
        "composite_effect": 0.10 * (b - a),
        "gross_supply_billions": gross,
        "supply_z": supply_z,
        "supply_reference_count": supply_n,
        "absorption_pressure": pressure,
        "A_absorption_z": a_z,
        "B_absorption_z": b_z,
        "auctions_used": count,
        "auction_offering_billions": amount,
        "A_reference_count": n_a,
        "B_reference_count": n_b,
        "auction_vintage_verified": False,
        "research_only": True,
    })

print("\n=== BASELINE RECONCILIATION ===")

errors = [
    abs(r["A_baseline_difference"])
    for r in results
    if r["A_baseline_difference"] is not None
]

print("Assessments:", len(results))
print("Comparable:", len(errors))

if errors:
    print("Mean absolute error:", mean(errors))
    print("Maximum absolute error:", max(errors))
    print("Matches within 0.01:", sum(
        e <= 0.01 for e in errors
    ))

print("\n=== SCORE DISTRIBUTIONS ===")

for model in ("A", "B"):

    values = [
        r[f"{model}_score"] for r in results
    ]

    print(
        model,
        "mean=", mean(values),
        "std=", pstdev(values),
        "max=", max(values),
        ">=50=", sum(v >= 50 for v in values),
    )

differences = [
    r["B_minus_A"] for r in results
]

print("\n=== CUTOFF SENSITIVITY ===")
print("Mean difference:", mean(differences))
print("Mean absolute difference:",
      mean(abs(x) for x in differences))
print("Maximum absolute difference:",
      max(abs(x) for x in differences))

print("\n=== LARGEST CUTOFF EFFECTS ===")

for r in sorted(
    results,
    key=lambda x: abs(x["B_minus_A"]),
    reverse=True,
)[:10]:
    print(r)

print("\n=== HIGHEST ORIGINAL SCORES ===")

for r in sorted(
    results,
    key=lambda x: x["A_score"],
    reverse=True,
)[:10]:
    print(r)

out = Path(
    "reports/treasury_market_activity_monthly_research.csv"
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

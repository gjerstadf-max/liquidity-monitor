"""Read-only Bank Funding baseline reconstruction."""

import csv
import json
import sqlite3
import hashlib

from pathlib import Path
from decimal import Decimal
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from statistics import mean, pstdev
from collections import Counter

from backend.services.freshness import (
    expected_system_liquidity_observation_date,
)

from backend.scoring.factors import (
    score_bank_funding,
)

DB = Path("data/liquidity.db").resolve()

PRIMARY = "fed_primary_credit"
SMALL = "bank_deposits_small"
LARGE = "bank_deposits_large"
TIME = "bank_large_time_deposits_small"

SYMBOLS = [PRIMARY, SMALL, LARGE, TIME]

conn = sqlite3.connect(
    DB.as_uri() + "?mode=ro", uri=True
)

conn.execute("PRAGMA query_only = ON")

ids = dict(conn.execute("""
    SELECT symbol, id
    FROM indicators
    WHERE category = 'bank_funding'
"""))

assert set(SYMBOLS) <= set(ids)


def load(symbol, vintage=None):

    if vintage is None:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observations
            WHERE indicator_id = ?
            ORDER BY observation_date
        """, (ids[symbol],)).fetchall()

    else:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observation_vintages
            WHERE indicator_id = ?
              AND vintage_date = ?
            ORDER BY observation_date
        """, (
            ids[symbol], str(vintage)
        )).fetchall()

    assert all(v is not None for _, v in rows)

    return [
        (date.fromisoformat(d), Decimal(str(v)))
        for d, v in rows
    ]


latest = {
    symbol: load(symbol)
    for symbol in SYMBOLS
}

print("=== BANK FUNDING SERIES COVERAGE ===")

for symbol, rows in latest.items():

    print("\nSeries:", symbol)

    print("Observations:", len(rows))

    if rows:

        print("First:", rows[0])
        print("Last:", rows[-1])

        print("Observation weekdays:", Counter(
            d.strftime("%A") for d, _ in rows
        ))

        gaps = [
            (b[0] - a[0]).days
            for a, b in zip(rows, rows[1:])
        ]

        print("Observation intervals:", dict(
            sorted(Counter(gaps).items())
        ))

        print("Latest observations:", rows[-5:])

    print("Vintage coverage:", conn.execute("""
        SELECT COUNT(*),
               COUNT(DISTINCT vintage_date),
               MIN(vintage_date),
               MAX(vintage_date)
        FROM observation_vintages
        WHERE indicator_id = ?
    """, (ids[symbol],)).fetchone())


def available(rows, cutoff):

    return [
        (d, v) for d, v in rows
        if d <= cutoff
    ]


def change(rows, lag):

    if len(rows) <= lag:
        raise RuntimeError(
            f"Insufficient history for {lag}w change"
        )

    current = rows[-1]
    previous = rows[-1-lag]

    pct = float(
        (current[1] / previous[1] - 1) * 100
    )

    return pct, (current[0] - previous[0]).days


def severity(primary, small, relative):

    confirmation = (
        small <= -1.0 or relative <= -2.5
    )

    severe_flight = (
        small <= -2.0 and relative <= -1.5
    )

    if primary >= 0.75:
        return "Critical"

    if primary >= 0.50 or (
        primary >= 0.25 and confirmation
    ):
        return "Warning"

    if primary >= 0.10 or severe_flight:
        return "Watch"

    return "Normal"


with open(
    "reports/pressure_monthly_calibration.csv",
    newline="",
) as f:

    baseline = list(csv.DictReader(f))

assert len(baseline) == 95

results = []

for row in baseline:

    d = date.fromisoformat(
        row["evaluation_date"]
    )

    cutoff = d - timedelta(days=1)

    morning = datetime.combine(
        d,
        time(hour=9),
        tzinfo=ZoneInfo("America/New_York"),
    )

    primary_cutoff = (
        expected_system_liquidity_observation_date(
            now=morning
        )
    )

    p = available(latest[PRIMARY], primary_cutoff)

    vintages = {
        symbol: load(symbol, cutoff)
        for symbol in (SMALL, LARGE, TIME)
    }

    small = available(vintages[SMALL], d)
    large = available(vintages[LARGE], d)
    td = available(vintages[TIME], d)

    result = {
        "evaluation_date": str(d),
        "vintage_date": str(cutoff),
        "expected_primary_date": str(primary_cutoff),
        "saved_score": row.get("bank_funding_score"),
        "saved_anchor": row.get(
            "bank_funding_observation_date"
        ),
        "saved_source_dates": row.get(
            "bank_funding_source_dates"
        ),
        "status": "unavailable",
    }

    if not p or len(small) < 14 or len(large) < 14:

        results.append(result)
        continue

    pd_, pv = p[-1]
    sd, sv = small[-1]
    ld, lv = large[-1]

    assert pv >= 0
    assert sv > 0 and lv > 0

    ratio = float(pv / (sv + lv) * 100)

    s4, s4days = change(small, 4)
    s13, s13days = change(small, 13)

    l4, l4days = change(large, 4)
    l13, l13days = change(large, 13)

    migration = s4 - l4

    td4 = (
        change(td, 4)[0]
        if len(td) >= 5 else None
    )

    score = score_bank_funding(
        primary_credit_pct_deposits=ratio,
        small_bank_deposits_4w_pct=s4,
        small_minus_large_4w_pp=migration,
    )

    primary_only = score_bank_funding(
        ratio, 0.0, 0.0
    )

    decline_only = score_bank_funding(
        0.0, s4, 0.0
    )

    migration_only = score_bank_funding(
        0.0, 0.0, migration
    )

    deposit_date = min(sd, ld)
    anchor = max(pd_, deposit_date)

    saved = result["saved_score"]

    result.update({
        "status": "calculated",
        "anchor": str(anchor),

        "primary_credit_date": str(pd_),
        "small_deposit_date": str(sd),
        "large_deposit_date": str(ld),
        "deposit_date": str(deposit_date),

        "primary_age_calendar_days": (d-pd_).days,
        "deposit_age_calendar_days": (
            d-deposit_date
        ).days,

        "primary_credit_billions": float(pv),
        "small_deposits_billions": float(sv),
        "large_deposits_billions": float(lv),

        "primary_credit_pct_deposits": ratio,
        "small_deposits_4w_pct": s4,
        "small_deposits_13w_pct": s13,
        "large_deposits_4w_pct": l4,
        "large_deposits_13w_pct": l13,
        "small_minus_large_4w_pp": migration,
        "small_time_deposits_4w_pct": td4,

        "small_4w_interval_days": s4days,
        "small_13w_interval_days": s13days,
        "large_4w_interval_days": l4days,
        "large_13w_interval_days": l13days,

        "primary_only_score": primary_only,
        "deposit_decline_points": decline_only,
        "migration_points": migration_only,

        "deposit_increment_after_cap":
            score-primary_only,

        "score": score,
        "severity": severity(ratio, s4, migration),

        "difference": (
            score-float(saved)
            if saved not in ("", None)
            else None
        ),

        "deposit_dates_aligned": sd == ld,

        "vintage_future_observations": sum(
            obs_date > cutoff
            for series in vintages.values()
            for obs_date, _ in series
        ),

        "supporting_time_series_available": bool(td),

        "primary_credit_vintage_verified": False,
        "research_only": True,
    })

    results.append(result)

conn.close()

calculated = [
    r for r in results
    if r["status"] == "calculated"
]

errors = [
    abs(r["difference"])
    for r in calculated
    if r["difference"] is not None
]

print("\n=== MONTHLY BASELINE RECONCILIATION ===")

print("Assessments:", len(results))
print("Calculated:", len(calculated))
print("Comparable:", len(errors))
print("Exact matches:", sum(
    e <= 0.000001 for e in errors
))

print("Maximum error:", max(errors) if errors else None)

print("Matching overall anchors:", sum(
    r["anchor"] == r["saved_anchor"]
    for r in calculated
))

print("\n=== BASELINE EXCEPTIONS ===")

for r in results:

    if (
        r["status"] != "calculated"
        or r.get("difference") is None
        or abs(r["difference"]) > 0.000001
        or r.get("anchor") != r.get("saved_anchor")
    ):
        print(r)


print("\n=== DATE ALIGNMENT AND FRESHNESS ===")

print("Matching small and large deposit dates:", sum(
    r["deposit_dates_aligned"] for r in calculated
))

for field in [
    "primary_age_calendar_days",
    "deposit_age_calendar_days",
    "small_4w_interval_days",
    "small_13w_interval_days",
    "large_4w_interval_days",
    "large_13w_interval_days",
]:

    print(field, dict(sorted(Counter(
        r[field] for r in calculated
    ).items())))

print("Vintage future observations:", sum(
    r["vintage_future_observations"]
    for r in calculated
))

print("Missing supporting time series:", sum(
    not r["supporting_time_series_available"]
    for r in calculated
))


print("\n=== SCORE DISTRIBUTION ===")

scores = [r["score"] for r in calculated]

if scores:

    print("Mean:", mean(scores))
    print("Standard deviation:", pstdev(scores))
    print("Maximum:", max(scores))
    print("Scores >=50:", sum(s >= 50 for s in scores))

    print("Severity:", Counter(
        r["severity"] for r in calculated
    ))

    for field in [
        "primary_only_score",
        "deposit_decline_points",
        "migration_points",
        "deposit_increment_after_cap",
    ]:

        values = [r[field] for r in calculated]

        print(
            field,
            "mean=", mean(values),
            "max=", max(values),
            "positive=", sum(v > 0 for v in values),
        )


def show(r):

    print(
        r["evaluation_date"],
        "primary=", r["primary_credit_date"],
        "deposits=", r["deposit_date"],
        "credit_B=", round(r["primary_credit_billions"], 3),
        "ratio_pct=", round(
            r["primary_credit_pct_deposits"], 4
        ),
        "small_4w=", round(r["small_deposits_4w_pct"], 3),
        "migration=", round(
            r["small_minus_large_4w_pp"], 3
        ),
        "primary_score=", round(r["primary_only_score"], 3),
        "deposit_increment=", round(
            r["deposit_increment_after_cap"], 3
        ),
        "score=", round(r["score"], 3),
        "severity=", r["severity"],
    )


print("\n=== HIGHEST MONTHLY SCORES ===")

for r in sorted(
    calculated,
    key=lambda r: r["score"],
    reverse=True,
)[:15]:
    show(r)


print("\n=== STRONGEST DEPOSIT DETERIORATION ===")

for r in sorted(
    calculated,
    key=lambda r: (
        r["deposit_decline_points"]
        + r["migration_points"]
    ),
    reverse=True,
)[:15]:
    show(r)


print("\n=== DEPOSIT WATCH WITHOUT PRIMARY CREDIT WATCH ===")

deposit_only_watch = [
    r for r in calculated
    if r["primary_credit_pct_deposits"] < 0.10
    and r["severity"] == "Watch"
]

print("Assessments:", len(deposit_only_watch))

for r in deposit_only_watch:
    show(r)


out = Path(
    "reports/bank_funding_monthly_baseline.csv"
)

fields = list(dict.fromkeys(
    k for r in results for k in r
))

with out.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=fields
    )

    writer.writeheader()
    writer.writerows(results)

print("\nReport:", out)

print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

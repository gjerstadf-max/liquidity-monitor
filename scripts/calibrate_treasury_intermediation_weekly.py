"""Weekly Treasury Intermediation research and revision sensitivity."""

import csv
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from datetime import date, timedelta
from statistics import mean, pstdev
from collections import Counter

from backend.scoring.factors import (
    score_treasury_intermediation,
    interpolate,
    TREASURY_INTERMEDIATION_Z_ANCHORS,
)

EVIDENCE = Path(
    "data/treasury_intermediation_evidence_20261217T154901Z.json"
)

AUDIT = Path(
    "reports/treasury_intermediation_source_audit.csv"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "2f3023fa970b8116a171c9382c53f2bbb"
    "cc6a006c44f5267199442df0454cb5f"
)

symbols = [
    "pd_treasury_positions",
    "pd_treasury_transactions",
    "pd_treasury_borrowed",
    "pd_treasury_fails_receive",
    "pd_treasury_fails_deliver",
]

with AUDIT.open(newline="") as f:
    audit = list(csv.DictReader(f))

assert len(audit) == 5712

core = [
    r for r in audit
    if r["symbol"] in symbols
]

assert Counter(r["status"] for r in core) == {
    "exact_match": 3562,
    "value_difference": 8,
}

assert len(core) == 3570

evidence = json.loads(EVIDENCE.read_bytes())

local = {s: {} for s in symbols}
official = {s: {} for s in symbols}
regimes = {}

for row in core:

    symbol = row["symbol"]
    day = date.fromisoformat(row["observation_date"])

    assert day not in local[symbol]

    local[symbol][day] = Decimal(row["local_billions"])
    official[symbol][day] = Decimal(row["source_billions"])

    regimes[day] = row["regime"]

# Independently verify audit values against frozen source evidence.

for symbol in symbols:

    raw = evidence["series"][symbol]["payload"]["pd"]["timeseries"]

    source = {
        date.fromisoformat(r["asofdate"]):
        Decimal(str(r["value"])) / Decimal("1000")
        for r in raw
        if date.fromisoformat(r["asofdate"]) in official[symbol]
    }

    assert source == official[symbol], symbol

dates = sorted(local[symbols[0]])

assert len(dates) == 714

assert dates == [
    dates[0] + timedelta(weeks=i)
    for i in range(714)
]

for symbol in symbols:
    assert set(local[symbol]) == set(dates)
    assert set(official[symbol]) == set(dates)


def zscore(values):

    values = [float(x) for x in values]

    assert len(values) == 52

    sd = pstdev(values)

    return (
        (values[-1] - mean(values)) / sd
        if sd else 0.0
    )


def change_z(values):

    assert len(values) == 56

    changes = [
        float(values[i] - values[i - 4])
        for i in range(4, 56)
    ]

    return zscore(changes)


def calculate(data, window):

    p, t, b, fr, fd = [
        [data[s][d] for d in window]
        for s in symbols
    ]

    fails = [a + b for a, b in zip(fr, fd)]

    pz = change_z(p)
    tz = change_z(t)
    bz = change_z(b)
    fz = change_z(fails)
    flz = zscore(fails[-52:])

    balance_z = abs(pz)
    load_z = max(tz, bz)
    friction_z = max(fz, flz)

    balance, load, friction = [
        interpolate(
            max(0.0, z),
            TREASURY_INTERMEDIATION_Z_ANCHORS,
        )
        for z in (balance_z, load_z, friction_z)
    ]

    convergence = 0.10 * min(
        balance, load, friction
    )

    score = score_treasury_intermediation(
        balance_sheet_adjustment_z=balance_z,
        intermediation_load_z=load_z,
        settlement_friction_z=friction_z,
    )

    elevated = sum(
        z >= 2.0
        for z in (balance_z, load_z, friction_z)
    )

    severity = (
        "Critical"
        if elevated == 3 and friction_z >= 3
        else "Warning"
        if elevated >= 2
        else "Watch"
        if elevated == 1
        else "Normal"
    )

    return {
        "score": score,
        "positions_change_z": pz,
        "transactions_change_z": tz,
        "borrowed_change_z": bz,
        "fails_change_z": fz,
        "fails_level_z": flz,
        "balance_z": balance_z,
        "load_z": load_z,
        "friction_z": friction_z,
        "balance_score": balance,
        "load_score": load,
        "friction_score": friction,
        "convergence": convergence,
        "elevated_dimensions": elevated,
        "severity": severity,
        "positions_billions": float(p[-1]),
        "transactions_billions": float(t[-1]),
        "borrowed_billions": float(b[-1]),
        "total_fails_billions": float(fails[-1]),
        "positions_change_4w": float(p[-1] - p[-5]),
        "fails_change_4w": float(fails[-1] - fails[-5]),
        "fails_to_transactions_ratio": (
            float(fails[-1] / t[-1])
            if t[-1] > 0 else None
        ),
    }


results = []

for i in range(55, len(dates)):

    window = dates[i - 55:i + 1]
    anchor = dates[i]

    # Preserve the existing nominal publication convention.
    # Holiday exceptions are not yet verified.

    release = anchor + timedelta(days=8)
    assessment = release + timedelta(days=1)

    a = calculate(local, window)
    b = calculate(official, window)

    row = {
        "observation_date": str(anchor),
        "scheduled_release_date": str(release),
        "scheduled_assessment_date": str(assessment),
        "regime": regimes[anchor],
        "cross_regime_window": (
            len({regimes[d] for d in window}) > 1
        ),
        "source_revision_verified": False,
        "intraday_vintage_verified": False,
        "publication_calendar_verified": False,
        "research_only": True,
    }

    row.update({f"local_{k}": v for k, v in a.items()})
    row.update({f"official_{k}": v for k, v in b.items()})

    row["score_difference"] = b["score"] - a["score"]

    row["composite_effect"] = (
        0.15 * row["score_difference"]
    )

    row["severity_changed"] = (
        a["severity"] != b["severity"]
    )

    results.append(row)

assert len(results) == 659

report = Path(
    "reports/treasury_intermediation_weekly.csv"
)

with report.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("=== WEEKLY COVERAGE ===")
print("Assessments:", len(results))
print("First:", results[0]["scheduled_assessment_date"])
print("Last:", results[-1]["scheduled_assessment_date"])
print("Cross-regime windows:", sum(
    r["cross_regime_window"] for r in results
))

print("\n=== SOURCE DIFFERENCE SENSITIVITY ===")

differences = [
    r["score_difference"] for r in results
]

print("Mean absolute difference:",
      mean(abs(x) for x in differences))

print("Maximum absolute difference:",
      max(abs(x) for x in differences))

print("Changed scores > 0.01:",
      sum(abs(x) > 0.01 for x in differences))

print("Severity changes:", sum(
    r["severity_changed"] for r in results
))

print("\n=== LARGEST SCORE DIFFERENCES ===")

for r in sorted(
    results,
    key=lambda x: abs(x["score_difference"]),
    reverse=True,
)[:10]:

    print(
        r["observation_date"],
        "local=", round(r["local_score"], 4),
        "official=", round(r["official_score"], 4),
        "difference=", round(r["score_difference"], 4),
        "composite=", round(r["composite_effect"], 4),
    )

print("\n=== WEEKLY SCORE DISTRIBUTIONS ===")

for version in ("local", "official"):

    scores = [
        r[f"{version}_score"] for r in results
    ]

    print(
        version,
        "mean=", round(mean(scores), 4),
        "std=", round(pstdev(scores), 4),
        "max=", round(max(scores), 4),
        ">=50=", sum(s >= 50 for s in scores),
    )

    print(Counter(
        r[f"{version}_severity"] for r in results
    ))

print("\n=== TOP 20 HISTORICAL SCORES ===")

for r in sorted(
    results,
    key=lambda x: x["official_score"],
    reverse=True,
)[:20]:

    print(
        r["scheduled_assessment_date"],
        "score=", round(r["official_score"], 2),
        "balance=", round(r["official_balance_score"], 2),
        "load=", round(r["official_load_score"], 2),
        "friction=", round(r["official_friction_score"], 2),
        r["official_severity"],
        "cross_regime=", r["cross_regime_window"],
    )

print("\n=== MONTHLY BASELINE RECONCILIATION ===")

with open(
    "reports/pressure_monthly_calibration.csv",
    newline="",
) as f:
    monthly = list(csv.DictReader(f))

errors = []
monthly_differences = []

for row in monthly:

    day = row["evaluation_date"]

    eligible = [
        r for r in results
        if r["scheduled_assessment_date"] <= day
    ]

    latest = eligible[-1]

    saved = float(
        row["treasury_intermediation_score"]
    )

    errors.append(
        abs(latest["local_score"] - saved)
    )

    monthly_differences.append(
        latest["official_score"] - saved
    )

print("Comparisons:", len(errors))
print("Local matches:", sum(e <= 0.01 for e in errors))
print("Local maximum error:", max(errors))
print("Official maximum absolute difference:",
      max(abs(e) for e in monthly_differences))

assert len(errors) == 95
assert max(errors) <= 0.01

print("\n=== SELECTED HISTORICAL WINDOWS ===")

for start, end in [
    ("2019-08-01", "2019-10-31"),
    ("2020-02-01", "2020-05-31"),
    ("2022-02-01", "2022-05-31"),
    ("2023-02-01", "2023-04-30"),
    ("2025-08-01", "2025-12-31"),
]:

    print("\nWindow:", start, end)

    for r in results:

        day = r["scheduled_assessment_date"]

        if start <= day <= end:

            print(
                day,
                "score=", round(r["official_score"], 2),
                "balance=", round(r["official_balance_z"], 2),
                "load=", round(r["official_load_z"], 2),
                "friction=", round(r["official_friction_z"], 2),
                r["official_severity"],
            )

print("\nReport:", report)
print("SHA256:", hashlib.sha256(
    report.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

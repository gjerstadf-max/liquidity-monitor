"""Commercial Paper publication-adjusted daily research."""

import csv
import json
import hashlib

from pathlib import Path
from datetime import date, timedelta
from decimal import Decimal
from bisect import bisect_right
from collections import Counter
from statistics import mean, pstdev

from backend.services.reference_rate_calendar import (
    is_fed_business_day,
)

from backend.scoring.factors import (
    score_commercial_paper,
)

EVIDENCE = Path(
    "data/commercial_paper_evidence_20261217T181313Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "557d0990e7347f7799838c3631e8d8a4c9"
    "80b985660a4d8805f225403bdb2c55"
)

evidence = json.loads(EVIDENCE.read_bytes())

AA = "cp_aa_nonfinancial_30d"
A2P2 = "cp_a2p2_nonfinancial_30d"


def source_values(payload):

    return {
        date.fromisoformat(r["date"]): (
            None if r["value"] == "."
            else Decimal(r["value"])
        )
        for r in payload["observations"]
    }


source = {
    symbol: source_values(
        evidence["latest"][symbol]["payload"]
    )
    for symbol in (AA, A2P2)
}

local = {
    symbol: {
        date.fromisoformat(d): Decimal(str(v))
        for d, v in
        evidence["latest"][symbol]["local_values"].items()
    }
    for symbol in (AA, A2P2)
}


def previous_business_day(d):

    d -= timedelta(days=1)

    while not is_fed_business_day(d):
        d -= timedelta(days=1)

    return d


def expected_observation_date(d):

    # Nominal publication:
    # observation -> next business day afternoon
    # -> following morning assessment.

    return previous_business_day(
        previous_business_day(d)
    )


def business_days_between(start, end):

    count = 0

    while start < end:

        start += timedelta(days=1)

        if is_fed_business_day(start):
            count += 1

    return count


def severity(spread, z, percentile):

    if spread >= 200:
        return "Critical"

    if spread >= 100:
        return "Warning"

    if spread >= 75 or (
        spread >= 50
        and (z >= 1.5 or percentile >= 90)
    ):
        return "Watch"

    return "Normal"


def calculate(a, b, dates, cutoff):

    index = bisect_right(dates, cutoff)

    window = dates[max(0, index - 60):index]

    if len(window) < 60:
        return None

    spreads = [
        float((b[d] - a[d]) * 100)
        for d in window
    ]

    anchor = window[-1]
    spread = spreads[-1]

    sd = pstdev(spreads)

    z = (
        (spread - mean(spreads)) / sd
        if sd else 0.0
    )

    percentile = (
        sum(v <= spread for v in spreads)
        / len(spreads) * 100
    )

    return {
        "anchor": anchor,
        "aa_rate": float(a[anchor]),
        "a2p2_rate": float(b[anchor]),
        "spread_bp": spread,
        "score": score_commercial_paper(spread),
        "zscore": z,
        "percentile": percentile,
        "severity": severity(spread, z, percentile),
        "spread_change_1obs_bp": spread - spreads[-2],
        "spread_change_5obs_bp": spread - spreads[-6],
        "spread_change_20obs_bp": spread - spreads[-21],
        "spread_average_20obs_bp": mean(spreads[-20:]),
        "spread_average_60obs_bp": mean(spreads),
    }


def common_dates(a, b):

    return sorted(
        d for d in set(a) & set(b)
        if a[d] is not None and b[d] is not None
    )


models = {
    "A": local,
    "B": source,
}

dates = {
    label: common_dates(data[AA], data[A2P2])
    for label, data in models.items()
}


def rate_status(series, d):

    if d not in series:
        return "source_date_absent"

    if series[d] is None:
        return "source_nonnumeric"

    return "available"


def evaluate(d):

    expected = expected_observation_date(d)

    row = {
        "evaluation_date": str(d),
        "expected_observation_date": str(expected),
    }

    for label, data in models.items():

        result = calculate(
            data[AA],
            data[A2P2],
            dates[label],
            expected,
        )

        if result is None:
            raise RuntimeError(
                f"Insufficient history: {label} {d}"
            )

        row.update({
            f"{label}_{k}": v
            for k, v in result.items()
        })

        anchor = result["anchor"]

        row[f"{label}_age_calendar_days"] = (
            d - anchor
        ).days

        row[f"{label}_additional_lag_business_days"] = (
            business_days_between(anchor, expected)
        )

    row["B_minus_A"] = row["B_score"] - row["A_score"]

    row["composite_effect"] = 0.08 * row["B_minus_A"]

    recent_dates = [expected]

    for _ in range(19):
        recent_dates.append(
            previous_business_day(recent_dates[-1])
        )

    for label, symbol in [
        ("aa", AA),
        ("a2p2", A2P2),
    ]:

        statuses = [
            rate_status(source[symbol], day)
            for day in recent_dates
        ]

        row[f"{label}_expected_date_status"] = statuses[0]

        for n in (5, 20):

            row[f"{label}_missing_last_{n}"] = sum(
                s != "available"
                for s in statuses[:n]
            )

    lag = row["B_additional_lag_business_days"]

    row["information_status"] = (
        "expected_date_available" if lag == 0
        else "additional_observation_lag"
    )

    row["nominal_publication_calendar_verified"] = False
    row["daily_vintage_verified"] = False
    row["research_only"] = True

    return row


print("=== MONTHLY PUBLICATION RECONCILIATION ===")

with open(
    "reports/pressure_monthly_calibration.csv",
    newline="",
) as f:

    baseline = list(csv.DictReader(f))

monthly = []

for r in baseline:

    d = date.fromisoformat(r["evaluation_date"])

    result = evaluate(d)

    cutoff = str(d - timedelta(days=1))

    vintage = evidence["vintages"][cutoff]

    va = source_values(vintage[AA]["payload"])
    vb = source_values(vintage[A2P2]["payload"])

    vdates = common_dates(va, vb)

    archived = calculate(
        va, vb, vdates,
        date.fromisoformat(cutoff),
    )

    assert archived is not None

    saved_score = float(r["commercial_paper_score"])

    assert abs(
        archived["score"] - saved_score
    ) <= 0.000001

    monthly.append({
        "evaluation_date": str(d),
        "expected_observation_date":
            result["expected_observation_date"],
        "alfred_anchor": str(archived["anchor"]),
        "nominal_source_anchor": str(result["B_anchor"]),
        "alfred_score": archived["score"],
        "nominal_source_score": result["B_score"],
        "alfred_severity": archived["severity"],
        "nominal_source_severity": result["B_severity"],
        "score_difference":
            result["B_score"] - archived["score"],
        "anchor_match":
            result["B_anchor"] == archived["anchor"],
    })

assert len(monthly) == 95

print("Assessments:", len(monthly))
print("Matching anchors:", sum(
    r["anchor_match"] for r in monthly
))
print("Maximum score difference:", max(
    abs(r["score_difference"]) for r in monthly
))

for r in monthly:

    if (
        not r["anchor_match"]
        or abs(r["score_difference"]) > 0.000001
        or r["alfred_severity"] != r["nominal_source_severity"]
    ):
        print(r)


print("\n=== DAILY RECONSTRUCTION ===")

with open(
    "reports/funding_repo_daily_research.csv",
    newline="",
) as f:

    assessments = list(csv.DictReader(f))

assert len(assessments) == 1969

daily = [
    evaluate(date.fromisoformat(r["evaluation_date"]))
    for r in assessments
]

for label in ("A", "B"):

    scores = [
        r[f"{label}_score"] for r in daily
    ]

    print("\nModel:", label)
    print("Mean:", mean(scores))
    print("Standard deviation:", pstdev(scores))
    print("Maximum:", max(scores))
    print("Scores >=50:", sum(s >= 50 for s in scores))

    print("Severity:", Counter(
        r[f"{label}_severity"] for r in daily
    ))

print("\n=== SOURCE SENSITIVITY ===")

differences = [r["B_minus_A"] for r in daily]

print("Mean absolute difference:",
      mean(abs(x) for x in differences))

print("Maximum absolute difference:",
      max(abs(x) for x in differences))


print("\n=== INFORMATION FRESHNESS ===")

lags = [
    r["B_additional_lag_business_days"]
    for r in daily
]

print("Additional business-day lag:", dict(sorted(
    Counter(lags).items()
)))

print("Expected-date AA status:", Counter(
    r["aa_expected_date_status"] for r in daily
))

print("Expected-date A2/P2 status:", Counter(
    r["a2p2_expected_date_status"] for r in daily
))

print("\n=== FRESHNESS POLICY SENSITIVITY ===")

for limit in (0, 1, 2, 3, 4, 5, 6):

    usable = [
        r for r in daily
        if r["B_additional_lag_business_days"] <= limit
    ]

    print(
        "Maximum additional lag:", limit,
        "Usable:", len(usable),
        "Coverage:", round(100 * len(usable) / len(daily), 2),
        "Excluded:", len(daily) - len(usable),
        "Excluded Normal:", sum(
            r["B_additional_lag_business_days"] > limit
            and r["B_severity"] == "Normal"
            for r in daily
        ),
    )

print("\n=== STALEST OBSERVATIONS ===")

for r in sorted(
    daily,
    key=lambda r: r["B_additional_lag_business_days"],
    reverse=True,
)[:15]:

    print(
        r["evaluation_date"],
        "expected=", r["expected_observation_date"],
        "actual=", r["B_anchor"],
        "lag=", r["B_additional_lag_business_days"],
        "spread=", r["B_spread_bp"],
        "severity=", r["B_severity"],
    )

print("\n=== HIGHEST DAILY SCORES ===")

for r in sorted(
    daily,
    key=lambda r: r["B_score"],
    reverse=True,
)[:15]:

    print(
        r["evaluation_date"],
        "anchor=", r["B_anchor"],
        "spread=", r["B_spread_bp"],
        "score=", r["B_score"],
        "severity=", r["B_severity"],
        "additional_lag=", r["B_additional_lag_business_days"],
    )


def save(path, rows):

    with open(path, "w", newline="") as f:

        writer = csv.DictWriter(
            f, fieldnames=list(rows[0])
        )

        writer.writeheader()
        writer.writerows(rows)

    print("\nReport:", path)
    print("SHA256:", hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest())


save(
    "reports/commercial_paper_publication_monthly.csv",
    monthly,
)

save(
    "reports/commercial_paper_daily_research.csv",
    daily,
)

print("Database writes: NONE")
print("Production changes: NONE")

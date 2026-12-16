"""Monthly Funding Conditions publication-vintage audit."""

import csv
import os
import statistics

from pathlib import Path
from datetime import date, timedelta
from collections import Counter

from scripts.pilot_funding_vintages import (
    fetch_vintage,
    calculate,
    local,
)


baseline = Path(
    "reports/pressure_monthly_calibration.csv"
)

report = Path(
    "reports/funding_vintage_monthly.csv"
)

first_sofr_vintage = date(2019, 3, 29)

with baseline.open(newline="") as f:
    assessments = list(csv.DictReader(f))

assert len(assessments) == 95

assert len({
    r["evaluation_date"] for r in assessments
}) == 95

results = {}


# Resume successful assessments if interrupted.

if report.exists():

    with report.open(newline="") as f:

        results = {
            row["evaluation_date"]: row
            for row in csv.DictReader(f)
            if row["status"] in (
                "all_four_available",
                "archive_unavailable",
            )
        }

    print("Previously completed:", len(results))


def checkpoint():

    rows = sorted(
        results.values(),
        key=lambda r: r["evaluation_date"],
    )

    fields = list(dict.fromkeys(
        key for row in rows for key in row
    ))

    temporary = report.with_suffix(".tmp")

    with temporary.open("w", newline="") as f:

        writer = csv.DictWriter(
            f,
            fieldnames=fields,
        )

        writer.writeheader()
        writer.writerows(rows)

    temporary.replace(report)


def record(row, label, metrics):

    for field in (
        "anchor",
        "spread",
        "zscore",
        "score",
        "window_days",
    ):
        row[f"{label}_{field}"] = metrics[field]

    row[f"{label}_observations"] = len(
        metrics["dates"]
    )


def differences(left, right, dates):

    return sum(
        left[symbol].get(day)
        != right[symbol].get(day)
        for symbol in ("SOFR", "EFFR")
        for day in dates
    )


def safe_error(exc):

    return str(exc).replace(
        os.environ["FRED_API_KEY"],
        "[REDACTED]",
    )[:500]


for number, original in enumerate(
    assessments, start=1
):

    iso = original["evaluation_date"]

    if iso in results:
        print(f"[{number}/95] {iso}: reused")
        continue

    assessment = date.fromisoformat(iso)
    vintage = assessment - timedelta(days=1)

    print(
        f"\n[{number}/95] {assessment}",
        flush=True,
    )

    row = {
        "evaluation_date": iso,
        "prior_vintage_date": str(vintage),
        "event": original.get("event", ""),
        "status": "pending",
        "original_score": original.get(
            "funding_conditions_score", ""
        ),
    }

    # A: existing historical construction.

    a = calculate(local, assessment)
    record(row, "A", a)

    if row["original_score"] not in ("", None):

        row["original_reconciliation"] = (
            a["score"]
            - float(row["original_score"])
        )

    # Do not manufacture unavailable vintages.

    if vintage < first_sofr_vintage:

        row["status"] = "archive_unavailable"
        results[iso] = row
        checkpoint()

        print("SOFR archive unavailable")
        continue

    errors = []

    # B and D: conservative PIT and date-matched local.

    try:

        prior = fetch_vintage(vintage)

        b = calculate(prior, assessment)

        d = calculate(
            local,
            assessment,
            selected=b["dates"],
        )

        record(row, "B", b)
        record(row, "D", d)

        row["publication_lag_effect"] = (
            d["score"] - a["score"]
        )

        row["vintage_effect"] = (
            b["score"] - d["score"]
        )

        row["prior_vintage_value_differences"] = (
            differences(prior, local, b["dates"])
        )

        row["anchor_lag_calendar_days"] = (
            a["anchor"] - b["anchor"]
        ).days

    except Exception as exc:

        errors.append(
            "Prior-day: " + safe_error(exc)
        )

    # C: assessment-day vintage.
    # This is NOT a verified morning information set.

    try:

        same_day = fetch_vintage(assessment)

        c = calculate(same_day, assessment)

        record(row, "C", c)

        row["same_day_effect"] = (
            c["score"] - a["score"]
        )

        row["same_day_dates_match"] = (
            c["dates"] == a["dates"]
        )

        row["same_day_value_differences"] = (
            differences(
                same_day,
                local,
                c["dates"],
            )
        )

    except Exception as exc:

        errors.append(
            "Assessment-day: " + safe_error(exc)
        )

    row["errors"] = " | ".join(errors)

    row["status"] = (
        "all_four_available"
        if all(
            f"{label}_score" in row
            for label in ("A", "B", "C", "D")
        )
        else "incomplete"
    )

    results[iso] = row
    checkpoint()

    print(
        "Scores:",
        {
            label: round(row[f"{label}_score"], 4)
            for label in ("A", "B", "C", "D")
            if f"{label}_score" in row
        },
    )

    print("Status:", row["status"], flush=True)


print("\n=== FUNDING VINTAGE CALIBRATION COMPLETE ===")

print("Assessment dates:", len(results))

for status, count in Counter(
    row["status"] for row in results.values()
).items():
    print(status, count)

for field in (
    "original_reconciliation",
    "publication_lag_effect",
    "vintage_effect",
    "same_day_effect",
):

    values = [
        float(row[field])
        for row in results.values()
        if row.get(field) not in (None, "")
    ]

    if values:

        print("\n", field)
        print("Observations:", len(values))
        print("Mean difference:", statistics.mean(values))
        print(
            "Mean absolute difference:",
            statistics.mean(map(abs, values)),
        )
        print(
            "Maximum absolute difference:",
            max(map(abs, values)),
        )

print("\nReport:", report)
print("Database writes: NONE")
print("Production changes: NONE")

"""Compare historical morning Funding Conditions cutoffs."""

import sqlite3
import pandas as pd

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.scoring.funding_reconstruction import (
    calculate_funding_reconstruction,
)

ET = ZoneInfo("America/New_York")

db = Path("data/liquidity.db").resolve()

source = Path("reports/funding_vintage_monthly.csv")

report = Path(
    "reports/funding_publication_adjusted_monthly.csv"
)

assert db.is_file()
assert source.is_file()

df = pd.read_csv(source)

assert len(df) == 95
assert df["evaluation_date"].is_unique

# Load existing observations from read-only SQLite.

with sqlite3.connect(
    db.as_uri() + "?mode=ro",
    uri=True,
) as conn:

    conn.execute("PRAGMA query_only = ON")

    def load(symbol):
        return {
            date.fromisoformat(day): Decimal(str(value))
            for day, value in conn.execute("""
                SELECT o.observation_date, o.value
                FROM observations o
                JOIN indicators i
                  ON i.id = o.indicator_id
                WHERE i.symbol = ?
            """, (symbol,))
        }

    sofr = load("sofr")
    effr = load("effr")

results = []

for original in df.to_dict("records"):

    row = original.copy()

    day = date.fromisoformat(
        row["evaluation_date"]
    )

    for label, hour, minute in [
        ("E", 9, 0),
        ("F", 9, 15),
    ]:

        assessment = datetime(
            day.year,
            day.month,
            day.day,
            hour,
            minute,
            tzinfo=ET,
        )

        try:

            result = calculate_funding_reconstruction(
                sofr,
                effr,
                assessment,
            )

            row[f"{label}_score"] = result["score"]

            row[f"{label}_anchor"] = str(
                result["observation_date"]
            )

            row[f"{label}_spread"] = result["spread_bp"]

            row[f"{label}_zscore"] = result["zscore_60d"]

            row[f"{label}_observations"] = (
                result["observations_used"]
            )

            row[f"{label}_window_days"] = (
                result["window_days"]
            )

            row[f"{label}_assessment_time"] = (
                result["assessment_time"]
            )

            row[f"{label}_sofr_publication"] = (
                result["sofr_publication_cutoff"]
            )

            row[f"{label}_effr_publication"] = (
                result["effr_publication_cutoff"]
            )

            row[f"{label}_information_quality"] = (
                result["information_quality"]
            )

            row[f"{label}_calendar_version"] = (
                result["calendar_version"]
            )

            row[f"{label}_intraday_verified"] = False
            row[f"{label}_status"] = "available"

        except Exception as exc:

            row[f"{label}_status"] = "unavailable"
            row[f"{label}_error"] = str(exc)

    results.append(row)

out = pd.DataFrame(results)

# Isolate the different information-policy effects.

out["morning_timing_effect"] = (
    out["F_score"] - out["E_score"]
)

out["morning_composite_effect"] = (
    out["morning_timing_effect"] * 0.20
)

out["E_vs_B"] = out["E_score"] - out["B_score"]

out["F_vs_C"] = out["F_score"] - out["C_score"]

out["F_vs_A"] = out["F_score"] - out["A_score"]

out.to_csv(report, index=False)

print("=== PUBLICATION-ADJUSTED COVERAGE ===")

for label in ("E", "F"):

    print("\nModel:", label)
    print(out[f"{label}_status"].value_counts())

    print(
        "Complete 60-observation histories:",
        (out[f"{label}_observations"] == 60).sum(),
    )

print("\n=== RECONCILIATION ===")

for field in [
    "E_vs_B",
    "F_vs_C",
    "F_vs_A",
    "morning_timing_effect",
    "morning_composite_effect",
]:

    values = out[field].dropna()

    print("\n", field)
    print("Observations:", len(values))
    print("Mean difference:", values.mean())
    print("Mean absolute difference:", values.abs().mean())
    print("Maximum absolute difference:", values.abs().max())
    print("Differences > 0.01:",
          (values.abs() > 0.01).sum())

print("\n=== OBSERVATION ANCHOR RECONCILIATION ===")

for left, right in [
    ("E", "B"),
    ("F", "C"),
    ("F", "A"),
]:

    columns = [
        f"{left}_anchor",
        f"{right}_anchor",
    ]

    paired = out.dropna(subset=columns)

    mismatch = paired[
        paired[columns[0]] != paired[columns[1]]
    ]

    print(
        f"\n{left} versus {right}:",
        len(mismatch),
        "anchor differences",
    )

    if not mismatch.empty:
        print(
            mismatch[
                ["evaluation_date"] + columns
            ].to_string(index=False)
        )

print("\n=== SCORE DISTRIBUTIONS ===")

columns = [
    "A_score",
    "B_score",
    "C_score",
    "E_score",
    "F_score",
]

print(
    out[columns].describe(
        percentiles=[.5, .75, .9, .95]
    ).round(4).to_string()
)

print("\n=== LARGEST MORNING TIMING EFFECTS ===")

out["absolute_timing_effect"] = (
    out["morning_timing_effect"].abs()
)

print(
    out.nlargest(
        15, "absolute_timing_effect"
    )[
        [
            "evaluation_date",
            "E_anchor",
            "F_anchor",
            "E_score",
            "F_score",
            "morning_timing_effect",
            "morning_composite_effect",
        ]
    ].round(4).to_string(index=False)
)

print("\n=== ELEVATED PRESSURE CLASSIFICATION ===")

paired = out.dropna(
    subset=["E_score", "F_score"]
)

print(
    "9:00 elevated:",
    (paired["E_score"] >= 50).sum(),
)

print(
    "9:15 elevated:",
    (paired["F_score"] >= 50).sum(),
)

print(
    "Classification changes:",
    (
        (paired["E_score"] >= 50)
        != (paired["F_score"] >= 50)
    ).sum(),
)

print("\nReport:", report)
print("Database writes: NONE")
print("Production changes: NONE")

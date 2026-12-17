"""Research-only daily Funding and Repo Pressure calibration."""

import json
import sqlite3
import hashlib
import pandas as pd

from pathlib import Path
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.services.freshness import is_fed_business_day

from backend.scoring.funding_reconstruction import (
    calculate_funding_reconstruction,
)

from backend.scoring.repo_reconstruction import (
    calculate_repo_reconstruction,
    CORE_SYMBOLS,
)

ET = ZoneInfo("America/New_York")

START = date(2019, 1, 11)
END = date(2026, 11, 13)

# Load frozen Funding Conditions evidence.

funding_db = Path(
    "data/funding_vintage_evidence_20261216.db"
).resolve()

assert hashlib.sha256(
    funding_db.read_bytes()
).hexdigest() == (
    "33a9f7754db2386f4be9da8aa1fc028eb"
    "8ce74ab8a506ce557d429cf38cf0759"
)

with sqlite3.connect(
    funding_db.as_uri() + "?mode=ro",
    uri=True,
) as conn:

    payload, checksum = conn.execute("""
        SELECT payload, sha256
        FROM snapshots
        WHERE snapshot_key = 'NYFED_LOCAL'
    """).fetchone()

    assert hashlib.sha256(
        payload.encode()
    ).hexdigest() == checksum

funding_data = {
    symbol: {
        date.fromisoformat(day): Decimal(value)
        for day, value in values.items()
    }
    for symbol, values in json.loads(payload).items()
}

# Load frozen repo evidence.

repo_path = Path(
    "data/repo_reference_evidence_20261216.json"
)

raw = repo_path.read_bytes()

assert hashlib.sha256(raw).hexdigest() == (
    "9a2c52b475d70f7862bff29228d619045629"
    "c234d67de71e60c9e316a60f28a5"
)

evidence = json.loads(raw)

fields = {
    "": "rate",
    "_p25": "percentile_25",
    "_p75": "percentile_75",
    "_p99": "percentile_99",
}

repo_data = {}

for symbol, records in evidence["rates"].items():

    for suffix, field in fields.items():

        name = symbol + suffix

        if name not in CORE_SYMBOLS:
            continue

        repo_data[name] = {
            date.fromisoformat(row["observation_date"]):
                Decimal(str(row[field]))
            for row in records
            if row.get(field) is not None
        }

assert set(repo_data) == set(CORE_SYMBOLS)

# Calculate daily assessments.

results = []

day = START

while day <= END:

    if is_fed_business_day(day):

        assessment = datetime(
            day.year, day.month, day.day,
            9, 15, tzinfo=ET,
        )

        row = {
            "evaluation_date": str(day),
            "assessment_time": assessment.isoformat(),
        }

        try:

            f = calculate_funding_reconstruction(
                funding_data["SOFR"],
                funding_data["EFFR"],
                assessment,
            )

            row.update({
                "funding_score": f["score"],
                "funding_anchor": str(f["observation_date"]),
                "funding_spread_bp": f["spread_bp"],
                "funding_zscore": f["zscore_60d"],
                "funding_status": "available",
            })

        except Exception as exc:

            row["funding_status"] = "unavailable"
            row["funding_error"] = str(exc)

        try:

            r = calculate_repo_reconstruction(
                repo_data,
                assessment,
            )

            row.update({
                "repo_score": r["score"],
                "repo_anchor": str(r["observation_date"]),
                "repo_funding": r["funding_dimension"],
                "repo_segmentation": r["segmentation_dimension"],
                "repo_dispersion": r["dispersion_dimension"],
                "repo_convergence": r["convergence_contribution"],
                "repo_internal_only": (
                    0.5 * r["segmentation_dimension"]
                    + 0.5 * r["dispersion_dimension"]
                ),
                "sofr_obfr_bp": r["sofr_obfr_bp"],
                "sofr_tgcr_bp": r["sofr_tgcr_bp"],
                "sofr_bgcr_bp": r["sofr_bgcr_bp"],
                "sofr_iqr_bp": r["sofr_iqr_bp"],
                "sofr_upper_tail_bp": r["sofr_upper_tail_bp"],
                "repo_status": "available",
            })

        except Exception as exc:

            row["repo_status"] = "unavailable"
            row["repo_error"] = str(exc)

        results.append(row)

    day += timedelta(days=1)

out = pd.DataFrame(results)

out["existing_combined_contribution"] = (
    0.20 * out["funding_score"]
    + 0.15 * out["repo_score"]
)

out["alternative_combined_contribution"] = (
    0.20 * out["funding_score"]
    + 0.15 * out["repo_internal_only"]
)

out["alternative_composite_effect"] = (
    out["alternative_combined_contribution"]
    - out["existing_combined_contribution"]
)

out["information_quality"] = "publication_adjusted"
out["intraday_vintage_verified"] = False

print("=== DAILY COVERAGE ===")

print("Assessment dates:", len(out))
print(out["funding_status"].value_counts())
print(out["repo_status"].value_counts())

print("\n=== UNAVAILABLE ASSESSMENTS ===")

unavailable = out[
    (out["funding_status"] != "available")
    | (out["repo_status"] != "available")
]

print(unavailable.to_string(index=False))

columns = [
    "funding_score",
    "repo_score",
    "repo_funding",
    "repo_segmentation",
    "repo_dispersion",
    "repo_internal_only",
]

print("\n=== DAILY PEARSON CORRELATIONS ===")
print(out[columns].corr().round(4).to_string())

print("\n=== DAILY SPEARMAN CORRELATIONS ===")
print(out[columns].rank().corr().round(4).to_string())

print("\n=== DAILY SCORE DISTRIBUTIONS ===")

print(
    out[columns].describe(
        percentiles=[.5, .75, .9, .95, .99]
    ).round(4).to_string()
)

# Examine relationships during elevated funding pressure.

stress = out[out["funding_score"] >= 50]

print("\n=== ELEVATED FUNDING PRESSURE ===")
print("Observations:", len(stress))
print(stress[columns].corr().round(4).to_string())

# Exploratory lead/lag analysis.
# Positive horizons mean future funding assessments.

print("\n=== LEAD/LAG CORRELATIONS ===")

for horizon in [0, 1, 2, 3, 5, 10]:

    future_funding = out["funding_score"].shift(-horizon)

    print(
        "Horizon:", horizon,
        "Existing repo:",
        round(out["repo_score"].corr(future_funding), 4),
        "Internal repo:",
        round(out["repo_internal_only"].corr(future_funding), 4),
        "Segmentation:",
        round(out["repo_segmentation"].corr(future_funding), 4),
        "Dispersion:",
        round(out["repo_dispersion"].corr(future_funding), 4),
    )

# Examine historical stress episodes.

episodes = {
    "September 2019": ("2019-09-03", "2019-10-04"),
    "March 2020": ("2020-02-24", "2020-04-03"),
    "March 2023": ("2023-03-01", "2023-03-31"),
    "2025 Funding Pressure": ("2025-09-02", "2025-12-19"),
}

for name, (start, end) in episodes.items():

    subset = out[
        out["evaluation_date"].between(start, end)
    ]

    print("\n===", name, "===")

    for column in [
        "funding_score",
        "repo_score",
        "repo_internal_only",
        "repo_segmentation",
        "repo_dispersion",
    ]:

        if subset[column].notna().any():

            peak = subset.loc[subset[column].idxmax()]

            print(
                column,
                "peak=", round(peak[column], 4),
                "date=", peak["evaluation_date"],
            )

    print(
        subset.nlargest(8, "funding_score")[
            [
                "evaluation_date",
                "funding_score",
                "repo_score",
                "repo_internal_only",
            ]
        ].round(4).to_string(index=False)
    )

report = Path(
    "reports/funding_repo_daily_research.csv"
)

out.to_csv(report, index=False)

print("\nReport:", report)
print("Database writes: NONE")
print("Production changes: NONE")

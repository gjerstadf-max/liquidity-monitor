"""Monthly Repo Market Pressure publication audit."""

import json
import hashlib
import pandas as pd

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.scoring.repo_reconstruction import (
    calculate_repo_reconstruction,
    CORE_SYMBOLS,
)

ET = ZoneInfo("America/New_York")

evidence_path = Path(
    "data/repo_reference_evidence_20261216.json"
)

expected_hash = (
    "9a2c52b475d70f7862bff29228d619045629"
    "c234d67de71e60c9e316a60f28a5"
)

raw = evidence_path.read_bytes()

assert hashlib.sha256(raw).hexdigest() == expected_hash

evidence = json.loads(raw)

fields = {
    "": "rate",
    "_p25": "percentile_25",
    "_p75": "percentile_75",
    "_p99": "percentile_99",
}

data = {}

for symbol, records in evidence["rates"].items():

    for suffix, field in fields.items():

        name = symbol + suffix

        if name not in CORE_SYMBOLS:
            continue

        data[name] = {
            date.fromisoformat(row["observation_date"]):
                Decimal(str(row[field]))
            for row in records
            if row.get(field) is not None
        }

assert set(data) == set(CORE_SYMBOLS)

baseline = pd.read_csv(
    "reports/pressure_monthly_calibration.csv"
)

assert len(baseline) == 95
assert baseline["evaluation_date"].is_unique

results = []

for original in baseline.to_dict("records"):

    day = date.fromisoformat(
        original["evaluation_date"]
    )

    row = {
        "evaluation_date": str(day),
        "A_score": original["repo_market_pressure_score"],
    }

    for label, hour, minute in [
        ("E", 9, 0),
        ("F", 9, 15),
    ]:

        assessment = datetime(
            day.year, day.month, day.day,
            hour, minute,
            tzinfo=ET,
        )

        try:

            result = calculate_repo_reconstruction(
                data,
                assessment,
            )

            for key, value in result.items():

                if isinstance(value, dict):
                    value = json.dumps(value)

                row[f"{label}_{key}"] = value

            row[f"{label}_status"] = "available"

        except Exception as exc:

            row[f"{label}_status"] = "unavailable"
            row[f"{label}_error"] = str(exc)

    results.append(row)

out = pd.DataFrame(results)

out["F_vs_A"] = out["F_score"] - out["A_score"]

out["morning_timing_effect"] = (
    out["F_score"] - out["E_score"]
)

out["composite_timing_effect"] = (
    out["morning_timing_effect"] * 0.15
)

print("=== PUBLICATION-ADJUSTED COVERAGE ===")

for label in ("E", "F"):
    print(label)
    print(out[f"{label}_status"].value_counts())

print("\n=== SCORE RECONCILIATION ===")

for field in (
    "F_vs_A",
    "morning_timing_effect",
    "composite_timing_effect",
):

    values = out[field].dropna()

    print("\n", field)
    print("Observations:", len(values))
    print("Mean difference:", values.mean())
    print("Mean absolute difference:", values.abs().mean())
    print("Maximum absolute difference:", values.abs().max())
    print("Changes > 0.01:", (values.abs() > .01).sum())

print("\n=== SCORE DISTRIBUTIONS ===")

print(
    out[["A_score", "E_score", "F_score"]]
    .describe(percentiles=[.5, .75, .9, .95])
    .round(4)
    .to_string()
)

print("\n=== LARGEST PUBLICATION TIMING EFFECTS ===")

out["abs_timing_effect"] = (
    out["morning_timing_effect"].abs()
)

print(
    out.nlargest(15, "abs_timing_effect")[
        [
            "evaluation_date",
            "E_score",
            "F_score",
            "morning_timing_effect",
            "composite_timing_effect",
        ]
    ].round(4).to_string(index=False)
)

print("\n=== AVERAGE INTERNAL CONTRIBUTIONS ===")

contribution_columns = [
    "F_funding_contribution",
    "F_segmentation_contribution",
    "F_dispersion_contribution",
    "F_convergence_contribution",
    "F_cap_adjustment",
]

print(
    out[contribution_columns]
    .mean()
    .round(4)
    .to_string()
)

# Preliminary redundancy analysis using the same
# scheduled 9:15 a.m. information policy.

funding = pd.read_csv(
    "reports/funding_publication_adjusted_monthly.csv"
)[["evaluation_date", "F_score"]].rename(
    columns={"F_score": "funding_score"}
)

out = out.merge(
    funding,
    on="evaluation_date",
    how="left",
    validate="one_to_one",
)

out["repo_internal_only"] = (
    0.50 * out["F_segmentation_dimension"]
    + 0.50 * out["F_dispersion_dimension"]
)

columns = [
    "funding_score",
    "F_score",
    "F_funding_dimension",
    "F_segmentation_dimension",
    "F_dispersion_dimension",
    "repo_internal_only",
]

print("\n=== PEARSON CORRELATIONS ===")

print(
    out[columns].corr()
    .round(4).to_string()
)

print("\n=== SPEARMAN RANK CORRELATIONS ===")

# Pearson correlation of average ranks.

print(
    out[columns].rank().corr()
    .round(4).to_string()
)

print("\n=== HIGHEST INTERNAL REPO PRESSURE ===")

print(
    out.nlargest(15, "repo_internal_only")[
        [
            "evaluation_date",
            "funding_score",
            "F_score",
            "F_funding_dimension",
            "F_segmentation_dimension",
            "F_dispersion_dimension",
            "repo_internal_only",
        ]
    ].round(4).to_string(index=False)
)

report = Path(
    "reports/repo_publication_adjusted_monthly.csv"
)

out.to_csv(report, index=False)

print("\nReport:", report)
print("Database writes: NONE")
print("Production changes: NONE")

"""Freeze Treasury Intermediation research with documented limitations."""

import hashlib
import json
import subprocess

from pathlib import Path
from datetime import datetime, timezone

import pandas as pd

weekly_path = Path(
    "reports/treasury_intermediation_weekly.csv"
)

evidence_path = Path(
    "data/treasury_intermediation_evidence_20261217T154901Z.json"
)

def sha256(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()

assert sha256(weekly_path) == (
    "ccce41cc54b797a87beaae2c60ec7dd357"
    "da841e31d915a87515c7afb9673986"
)

assert sha256(evidence_path) == (
    "2f3023fa970b8116a171c9382c53f2bbb"
    "cc6a006c44f5267199442df0454cb5f"
)

w = pd.read_csv(
    weekly_path,
    parse_dates=[
        "observation_date",
        "scheduled_release_date",
        "scheduled_assessment_date",
    ],
)

assert len(w) == 659

r = w["scheduled_release_date"]

assert (r.dt.weekday == 3).all()

# Sensitivity scenario only.
# Actual historical release timestamps are not verified.

holiday = (
    ((r.dt.month == 1) & (r.dt.day == 1))
    | ((r.dt.month == 7) & (r.dt.day == 4))
    | ((r.dt.month == 11) & (r.dt.day == 11))
    | ((r.dt.month == 12) & (r.dt.day == 25))
    | (
        (r.dt.month == 11)
        & r.dt.day.between(22, 28)
    )
    | (
        (r.dt.year >= 2021)
        & (r.dt.month == 6)
        & (r.dt.day == 19)
    )
)

w["holiday_release_scenario"] = holiday

w["delayed_assessment_date"] = (
    w["scheduled_assessment_date"]
    + pd.to_timedelta(holiday.astype(int), unit="D")
)

def compare(dates, frequency):

    result = pd.DataFrame({
        "evaluation_date": pd.to_datetime(dates)
    }).sort_values("evaluation_date")

    result["frequency"] = frequency

    fields = [
        "observation_date",
        "official_score",
        "official_severity",
    ]

    for label, column in [
        ("nominal", "scheduled_assessment_date"),
        ("delayed", "delayed_assessment_date"),
    ]:

        source = w[[column] + fields].rename(
            columns={
                column: "available",
                **{
                    field: f"{label}_{field}"
                    for field in fields
                },
            }
        )

        result = pd.merge_asof(
            result,
            source.sort_values("available"),
            left_on="evaluation_date",
            right_on="available",
        ).drop(columns="available")

    result["score_difference"] = (
        result["delayed_official_score"]
        - result["nominal_official_score"]
    )

    result["composite_effect"] = (
        0.15 * result["score_difference"]
    )

    result["anchor_changed"] = (
        result["nominal_observation_date"]
        != result["delayed_observation_date"]
    )

    result["severity_changed"] = (
        result["nominal_official_severity"]
        != result["delayed_official_severity"]
    )

    result["actual_release_verified"] = False
    result["research_only"] = True

    assert result["score_difference"].notna().all()

    return result


daily = pd.read_csv(
    "reports/funding_repo_daily_research.csv"
)

monthly = pd.read_csv(
    "reports/pressure_monthly_calibration.csv"
)

a = compare(daily["evaluation_date"], "daily")
b = compare(monthly["evaluation_date"], "monthly")

assert len(a) == 1969
assert len(b) == 95

out = Path(
    "reports/treasury_intermediation_calendar_sensitivity.csv"
)

pd.concat([a, b], ignore_index=True).to_csv(
    out, index=False
)

summary = {}

for name, frame in [("daily", a), ("monthly", b)]:

    summary[name] = {
        "assessments": len(frame),
        "anchor_changes": int(
            frame["anchor_changed"].sum()
        ),
        "severity_changes": int(
            frame["severity_changed"].sum()
        ),
        "mean_absolute_score_difference": float(
            frame["score_difference"].abs().mean()
        ),
        "maximum_absolute_score_difference": float(
            frame["score_difference"].abs().max()
        ),
        "maximum_absolute_composite_effect": float(
            frame["composite_effect"].abs().max()
        ),
    }

    print("\n", name, summary[name])

    print(
        frame.loc[frame["anchor_changed"]]
        .to_string(index=False)
    )

reports = [
    weekly_path,
    out,
    Path(
        "reports/treasury_intermediation_source_audit.csv"
    ),
]

manifest = {
    "factor": "Treasury Intermediation",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "base_revision": subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip(),
    "factor_weight": 0.15,
    "internal_weights": {
        "balance_sheet": 0.25,
        "intermediation_load": 0.25,
        "settlement_friction": 0.50,
    },
    "core_observations": 3570,
    "core_exact_matches": 3562,
    "core_value_differences": 8,
    "total_value_differences": 23,
    "source_nonnumeric": 592,
    "weekly_scores": len(w),
    "monthly_baseline_matches": 95,
    "cross_regime_windows": int(
        w["cross_regime_window"].sum()
    ),
    "holiday_release_scenarios": int(holiday.sum()),
    "calendar_sensitivity": summary,
    "historical_vintage_verified": False,
    "actual_publication_calendar_verified": False,
    "reporting_regime_comparability_verified": False,
    "ofr_archive_series_identified": 0,
    "alfred_equivalent_archive_confirmed": False,
    "information_quality": (
        "nominal_publication_adjusted_latest_values"
    ),
    "early_warning_effectiveness_established": False,
    "production_model_changed": False,
    "research_only": True,
    "evidence_checksum": sha256(evidence_path),
    "report_checksums": {
        str(path): sha256(path) for path in reports
    },
}

path = Path(
    "reports/treasury_intermediation_manifest.json"
)

path.write_text(json.dumps(manifest, indent=2) + "\n")

print("\n=== MANIFEST ===")
print(path.read_text())

print("Database writes: NONE")
print("Production changes: NONE")

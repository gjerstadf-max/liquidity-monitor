"""Freeze Commercial Paper historical research."""

import json
import hashlib
import subprocess

from pathlib import Path
from datetime import datetime, timezone

import pandas as pd


def sha256(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()


evidence = {
    "data/commercial_paper_evidence_20261217T181313Z.json":
        "557d0990e7347f7799838c3631e8d8a4c9"
        "80b985660a4d8805f225403bdb2c55",

    "data/cp_publication_exceptions_20261217T182617Z.json":
        "be90c61804297c69288053578f591c1bd"
        "e4c393aa6a9ec0121b1c637fc91aed9",
}

verified_reports = {
    "reports/commercial_paper_source_audit.csv":
        "176608f0480e8934ced937e03e3f3b359"
        "fcf5114e7ac2f2533c772964d0ddcf1",

    "reports/commercial_paper_vintage_audit.csv":
        "8cbea6f4795fbd68ca2bcbb2d2aa6fa901"
        "eb7b156dc8bbbe3d9ecfe3477d4fe7",

    "reports/commercial_paper_publication_monthly.csv":
        "cf4c8e7c9a21a5065eecff2c7af8e2a09"
        "6f68137630d8302572d81af88fd4c8e",

    "reports/commercial_paper_daily_research.csv":
        "cd276bf3b1263854d4a1316d9a87a9fa8"
        "8f7e3e9881f76a7b0d005a60a3b9107",

    "reports/commercial_paper_outstanding_research.csv":
        "61db82505bfc98fef62e65e89e39662a3"
        "d48531d6b2fc5c9cd9ac1120dbcc0b7",

    "reports/commercial_paper_outstanding_outcomes.csv":
        "fd6e6a6ffb46bd4b9db9dd343c154352"
        "3b4b68712d612a455ff350184d4bd08f",
}

for path, expected in {
    **evidence,
    **verified_reports,
}.items():

    assert sha256(path) == expected, (
        f"Checksum mismatch: {path}"
    )


reports = [
    *verified_reports,
    "reports/commercial_paper_forward_outcomes.csv",
    "reports/commercial_paper_episodes.csv",
    "reports/commercial_paper_cross_factor_research.csv",
]

source = pd.read_csv(
    "reports/commercial_paper_source_audit.csv"
)

vintages = pd.read_csv(
    "reports/commercial_paper_vintage_audit.csv"
)

monthly = pd.read_csv(
    "reports/commercial_paper_publication_monthly.csv"
)

daily = pd.read_csv(
    "reports/commercial_paper_daily_research.csv"
)

episodes = pd.read_csv(
    "reports/commercial_paper_episodes.csv"
)

forward = pd.read_csv(
    "reports/commercial_paper_forward_outcomes.csv"
)

outstanding = pd.read_csv(
    "reports/commercial_paper_outstanding_outcomes.csv"
)

assert (source["status"] == "exact_match").sum() == 15442
assert (source["status"] == "value_difference").sum() == 0
assert (source["status"] == "recoverable_local_missing").sum() == 0

assert len(vintages) == 95
assert vintages["window_dates_match"].all()
assert vintages["values_compared"].sum() == 11400
assert vintages["value_differences"].sum() == 0
assert vintages["score_difference"].abs().max() == 0

assert len(monthly) == 95
assert monthly["anchor_match"].sum() == 91

assert len(daily) == 1969
assert daily["B_minus_A"].abs().max() == 0

assert len(episodes) == 8
assert episodes["eligible_onset"].sum() == 7

assert len(forward) == 14
assert forward['condition'].nunique() == 14
assert len(outstanding) == 20

lag = daily["B_additional_lag_business_days"]

assert (lag == 0).sum() == 1624
assert (lag <= 2).sum() == 1899
assert (lag > 2).sum() == 70

assert (daily["B_score"] >= 50).sum() == 37

manifest = {
    "factor": "Commercial Paper",
    "created_at": datetime.now(timezone.utc).isoformat(),

    "base_revision": subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip(),

    "factor_weight": 0.08,

    "scoring_anchors": [
        [0, 0],
        [50, 10],
        [75, 25],
        [100, 50],
        [200, 75],
        [250, 100],
    ],

    "latest_source_exact_matches": 15442,
    "latest_source_value_differences": 0,
    "historical_recoverable_missing": 0,

    "monthly_vintages_verified": 95,
    "vintage_rate_comparisons": 11400,
    "vintage_rate_differences": 0,
    "monthly_score_differences": 0,

    "nominal_publication_anchor_matches": 91,
    "nominal_publication_anchor_exceptions": 4,

    "publication_exception_dates": [
        "2022-05-13",
        "2022-06-10",
        "2022-07-08",
        "2025-01-10",
    ],

    "maximum_nominal_score_difference": float(
        monthly["score_difference"].abs().max()
    ),

    "daily_assessments": 1969,
    "daily_score_mean": float(daily["B_score"].mean()),
    "daily_score_std": float(daily["B_score"].std(ddof=0)),
    "daily_score_maximum": float(daily["B_score"].max()),

    "daily_scores_ge_50": 37,

    "daily_severity_counts": {
        str(k): int(v)
        for k, v in
        daily["B_severity"].value_counts().items()
    },

    "expected_date_available": 1624,
    "additional_lag_1_or_2": 275,
    "additional_lag_above_2": 70,

    "candidate_maximum_additional_lag_business_days": 2,
    "candidate_freshness_policy_adopted": False,

    "elevated_episodes": 8,
    "eligible_episode_onsets": 7,

    "episode_events_next_20": int(
        episodes.loc[
            episodes["eligible_onset"], "event_20"
        ].sum()
    ),

    "outstanding_publication_delay_scenarios": [7, 14],

    "outstanding_balances_weighted": False,
    "missing_rate_frequency_weighted": False,
    "statistical_watch_weighted": False,

    "monthly_daily_vintages_verified": True,
    "full_daily_vintages_verified": False,
    "intraday_publication_verified": False,
    "nominal_publication_calendar_verified": False,

    "outstanding_vintage_verified": False,
    "outstanding_publication_verified": False,

    "early_warning_effectiveness_established": False,
    "out_of_sample_validation_completed": False,

    "scoring_methodology_changed": False,
    "production_model_changed": False,
    "research_only": True,

    "pending_operational_improvements": [
        "Distinguish stale observations from Normal conditions",
        "Validate CP-specific publication calendar",
        "Investigate additional ALFRED publication delays",
        "Evaluate composite coverage under candidate freshness policy",
        "Preserve outstanding balances as unweighted context",
    ],

    "historical_analogue_candidates": [
        "March-May 2020 corporate funding stress and recovery",
        "March 2023 isolated elevated credit premium",
    ],

    "evidence_checksums": evidence,

    "report_checksums": {
        path: sha256(path)
        for path in reports
    },
}

out = Path(
    "reports/commercial_paper_manifest.json"
)

out.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print(out.read_text())
print("Database writes: NONE")
print("Production changes: NONE")

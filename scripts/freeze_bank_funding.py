"""Freeze Bank Funding historical research baseline."""

import json
import hashlib
import subprocess
import pandas as pd

from pathlib import Path
from datetime import datetime, timezone


def sha256(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()


evidence = {
    "data/bank_funding_evidence_20261217T194226Z.json":
        "a31f3f67ef61d5c5589ef1ed0df762700"
        "bac0ba7a8d2a3b991adde8e07201f91",

    "data/bank_funding_facilities_20261217T203900Z.json":
        "4f67147f80acf97887d89796500652518"
        "036c4feb31f2cab1846f1872db7df46",
}

reports = {
    "reports/bank_funding_monthly_baseline.csv":
        "796bbed34cc3c633384155e09e0cb1db"
        "3b15b53741ad7b1e03fb50ea5549976f",

    "reports/bank_funding_source_audit.csv":
        "8f9ce01bbfdd9c98c66b1bb5860e56424"
        "18b3c241b0a4adeacf1d5906fde8aee",

    "reports/bank_funding_vintage_audit.csv":
        "624d828d143e7360fbbd7cc2c9c189ca7"
        "d92749c5b6f3142bc745dacf2aacfa8",

    "reports/bank_funding_revision_sensitivity.csv":
        "f3fd1ac31648869775288dc20f0db9a82"
        "c2f486f979ee50557d12c07222ba0cb",

    "reports/bank_funding_weekly_pit_research.csv":
        "fcd3b220ca2c26f78157d743e7a2b2712"
        "10febb9f372d9813323bac302d4db61",

    "reports/bank_funding_forward_outcomes.csv":
        "d9277c099f407bbd30a1e51df32da940f"
        "38041b43342857e74a6d38fe1dc1e2b",

    "reports/bank_funding_forward_event_details.csv":
        "9189d7fa3985b8c5211fa58c1829db499"
        "5e4fecfb72cb0f721e5924bd8722cb7",

    "reports/bank_funding_vulnerability_research.csv":
        "5a66055b85d5edb4d58230fdff2f47cb"
        "28ef11ca38158138c22f8bcb3286ceb6",

    "reports/bank_funding_facility_research.csv":
        "8882925e64bb78d8e3311ff53ae15f0d"
        "8c63558c921534b510d09116e49b8ce4",
}

for path, expected in {
    **evidence,
    **reports,
}.items():

    assert sha256(path) == expected, (
        f"Checksum mismatch: {path}"
    )

print("Evidence and report checksums verified.")


source = pd.read_csv(
    "reports/bank_funding_source_audit.csv"
)

monthly = pd.read_csv(
    "reports/bank_funding_vintage_audit.csv"
)

weekly = pd.read_csv(
    "reports/bank_funding_weekly_pit_research.csv"
)

revision = pd.read_csv(
    "reports/bank_funding_revision_sensitivity.csv"
)

forward = pd.read_csv(
    "reports/bank_funding_forward_outcomes.csv"
)

facilities = pd.read_csv(
    "reports/bank_funding_facility_research.csv"
)

assert len(source) == 7151
assert (source["status"] == "exact_match").sum() == 1262
assert (source["status"] == "value_difference").sum() == 5889

assert len(monthly) == 95
assert monthly["original_anchor_match"].all()
assert monthly["primary_anchor_matches_B"].all()

assert monthly["C_minus_B"].abs().max() <= .000001

assert (
    monthly["primary_value_difference_billions"]
    .abs().max() == 0
)

deposit_comparisons = 0

for symbol in [
    "bank_deposits_small",
    "bank_deposits_large",
    "bank_large_time_deposits_small",
]:

    assert monthly[f"{symbol}_window_match"].all()

    assert (
        monthly[f"{symbol}_value_differences"]
        .sum() == 0
    )

    deposit_comparisons += int(
        monthly[f"{symbol}_values_compared"].sum()
    )

assert deposit_comparisons == 3990

assert len(weekly) == 410
assert weekly["evaluation_date"].is_unique
assert (weekly["status"] == "calculated").all()

assert weekly["severity"].value_counts().to_dict() == {
    "Normal": 392,
    "Watch": 8,
    "Warning": 9,
    "Critical": 1,
}

matched = weekly.merge(
    monthly[["evaluation_date", "C_score"]],
    on="evaluation_date",
    validate="one_to_one",
)

assert len(matched) == 94

assert (
    matched["bank_funding_score"] - matched["C_score"]
).abs().max() <= .000001

assert len(revision) == 95

assert (
    revision["D_severity"] == revision["E_severity"]
).all()

assert len(facilities) == 107

for label in ["btfp", "other_credit"]:

    assert facilities[f"{label}_bn"].notna().all()

    assert (
        facilities[f"{label}_vintage_difference_bn"]
        .abs().max() == 0
    )


# Preserve checksums for the individual vintage cache files.

cache = Path("data/bank_funding_weekly_vintages")

monthly_evidence = json.loads(
    Path(
        "data/bank_funding_evidence_20261217T194226Z.json"
    ).read_bytes()
)

symbols = [
    "fed_primary_credit",
    "bank_deposits_small",
    "bank_deposits_large",
    "bank_large_time_deposits_small",
]

cache_checksums = {}
reused = 0

for cutoff in weekly["vintage_date"]:

    for symbol in symbols:

        existing = monthly_evidence[
            "vintages"
        ].get(cutoff, {}).get(symbol)

        if existing is not None:
            reused += 1
            continue

        path = cache / f"{symbol}_{cutoff}.json"

        assert path.exists(), f"Missing evidence: {path}"

        cache_checksums[str(path)] = sha256(path)

assert reused == 376
assert len(cache_checksums) == 1264


candidate = forward.loc[
    (forward["outcome"] == "bank_watch")
    & (
        forward["condition"]
        == "Time deposit share up >=0.5pp"
    )
    & (forward["horizon_weeks"] == 8)
]

assert len(candidate) == 1

candidate = candidate.iloc[0]

assert candidate["assessments"] == 13
assert candidate["positive_assessments"] == 5
assert candidate["distinct_event_dates"] == 1


manifest = {
    "factor": "Bank Funding",

    "created_at": datetime.now(
        timezone.utc
    ).isoformat(),

    "base_revision": subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip(),

    "factor_weight": 0.10,

    "primary_credit_scoring_anchors": [
        [0.00, 0],
        [0.10, 25],
        [0.25, 40],
        [0.50, 60],
        [0.75, 85],
        [1.00, 100],
    ],

    "maximum_deposit_increment": 15,

    "monthly_assessments": 95,
    "monthly_deposit_vintage_comparisons": 3990,
    "monthly_primary_vintage_comparisons": 95,
    "monthly_vintage_value_differences": 0,

    "calendar_correction_date": "2025-01-10",

    "calendar_maximum_score_effect": float(
        monthly["B_minus_A"].abs().max()
    ),

    "weekly_assessments": 410,
    "weekly_series_snapshots": 1640,
    "weekly_reused_monthly_snapshots": reused,
    "weekly_additional_snapshots": len(cache_checksums),

    "weekly_monthly_overlap": 94,
    "weekly_monthly_score_differences": 0,

    "weekly_mean_score": float(
        weekly["bank_funding_score"].mean()
    ),

    "weekly_maximum_score": float(
        weekly["bank_funding_score"].max()
    ),

    "weekly_severity_counts": {
        str(k): int(v)
        for k, v in
        weekly["severity"].value_counts().items()
    },

    "primary_credit_distinct_watch_onsets": 2,
    "deposit_only_watch_assessments": 0,

    "latest_h8_value_differences": 5889,

    "maximum_local_vs_source_score_effect": float(
        revision["E_minus_D"].abs().max()
    ),

    "local_vs_source_severity_changes": 0,

    "time_deposit_share_candidate": {
        "threshold_4w_percentage_points": 0.5,
        "eligible_assessments": 13,
        "positive_8w_assessments": 5,
        "distinct_stress_onsets": 1,
        "weighted": False,
        "out_of_sample_validated": False,
    },

    "facility_research_assessments": 107,
    "facility_vintage_comparisons": 214,
    "facility_value_differences": 0,

    "alternative_facilities_weighted": False,

    "h8_revision_discontinuity": {
        "vintage_before": "2022-10-13",
        "vintage_after": "2022-10-20",
        "matched_observation_date": "2022-09-28",
        "share_before_pct": 7.7189,
        "share_after_pct": 6.5191,
        "revision_pp": -1.1998,
        "exact_revision_cause_verified": False,
    },

    "weekly_prior_day_vintages_retrieved": True,
    "full_daily_vintages_verified": False,
    "intraday_publication_verified": False,

    "early_warning_effectiveness_established": False,
    "out_of_sample_validation_completed": False,

    "pending_operational_improvements": [
        "Revision-aware H8 observation refresh",
        "Preserve separate primary and deposit source dates",
        "Separate supporting time deposit availability",
        "Calculate acceleration within consistent vintages",
        "Unweighted funding composition diagnostics",
        "Unweighted alternative lending facility diagnostics",
    ],

    "historical_analogue_candidates": [
        "March 2020 emergency borrowing",
        "Late 2022 funding composition deterioration",
        "March 2023 acute banking crisis",
        "May 2023 facility substitution",
        "January 2024 BTFP pricing incentives",
        "2024-2025 BTFP runoff",
    ],

    "scoring_methodology_changed": False,
    "production_model_changed": False,
    "research_only": True,

    "evidence_checksums": evidence,
    "report_checksums": reports,
    "weekly_cache_checksums": cache_checksums,
}

path = Path("reports/bank_funding_manifest.json")

path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== BANK FUNDING FREEZE VALIDATED ===")
print("Monthly assessments:", len(monthly))
print("Weekly assessments:", len(weekly))
print("Facility assessments:", len(facilities))
print("Additional vintage snapshots:", len(cache_checksums))
print("Manifest:", path)
print("SHA256:", sha256(path))
print("Database writes: NONE")
print("Production changes: NONE")

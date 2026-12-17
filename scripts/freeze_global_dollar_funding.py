"""Freeze Global Dollar Funding historical research."""

import json
import hashlib
import subprocess
import pandas as pd

from pathlib import Path
from datetime import datetime, timezone


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


evidence = {
    "data/global_dollar_funding_evidence_20261217T212948Z.json":
        "b21b3373590831371c1f8be30b68e4ee"
        "ed3df103fdc588b03078e71a78874074",
}

reports = {
    "reports/global_dollar_funding_source_audit.csv":
        "1dd3ff79f30d06eca22d0f3c1b300096"
        "ac232a2657d1911a3f008cd3c261a8a8",

    "reports/global_dollar_funding_monthly_audit.csv":
        "35cb3c3e99683a37b24cb1a8a95b574cc"
        "10dfc8d8337831782dd4ed8525ba254",

    "reports/global_dollar_funding_weekly_pit_research.csv":
        "36b11820ee3046e4784335a96a0fd19f"
        "ef55729a9bd6b0025af28018ce62d3c8",

    "reports/global_dollar_funding_forward_outcomes.csv":
        "9fd4a0fba911ceec8456172c229131911"
        "14618d285815c6e1e34972f67308ba5",

    "reports/global_dollar_funding_forward_event_details.csv":
        "fd3777929f63075170cd5d92646f44b"
        "809e4d8ce2434c4983e3c0c9256cadf75",

    "reports/global_dollar_funding_episodes.csv":
        "e1e6313a17251360044c425c1872668"
        "f21f6042b316f4ec9ca2f3228e9c83646",
}

for path, expected in {**evidence, **reports}.items():

    assert sha256(path) == expected, (
        f"Checksum mismatch: {path}"
    )

print("Evidence and report checksums verified.")

source = pd.read_csv(
    "reports/global_dollar_funding_source_audit.csv"
)

monthly = pd.read_csv(
    "reports/global_dollar_funding_monthly_audit.csv"
)

weekly = pd.read_csv(
    "reports/global_dollar_funding_weekly_pit_research.csv"
)

forward = pd.read_csv(
    "reports/global_dollar_funding_forward_outcomes.csv"
)

episodes = pd.read_csv(
    "reports/global_dollar_funding_episodes.csv"
)

repair_path = Path(
    "reports/global_dollar_funding_vintage_repair.json"
)

repair = json.loads(repair_path.read_bytes())

assert repair["verified"]
assert abs(repair["recovered_score"] - 91.48562) < .000001

assert len(source) == 2504
assert (source["status"] == "exact_match").all()

assert len(monthly) == 95
assert (monthly["B_status"] == "calculated").sum() == 94
assert (monthly["C_status"] == "calculated").all()
assert monthly["C_minus_B"].abs().max() == 0

assert (
    monthly["central_bank_liquidity_swaps_values_compared"]
    .sum() == 380
)

assert monthly["fima_repo_values_compared"].sum() == 316

for symbol in [
    "central_bank_liquidity_swaps",
    "fima_repo",
]:

    assert monthly[f"{symbol}_value_differences"].sum() == 0


assert len(weekly) == 410
assert weekly["evaluation_date"].is_unique
assert (weekly["status"] == "calculated").all()

assert weekly["severity"].value_counts().to_dict() == {
    "Normal": 369,
    "Watch": 15,
    "Warning": 13,
    "Critical": 13,
}

assert (weekly["global_dollar_score"] >= 50).sum() == 26

assert weekly["swap_latest_values_compared"].sum() == 1640
assert weekly["fima_latest_values_compared"].sum() == 1374

for prefix in ["swap", "fima"]:
    assert weekly[f"{prefix}_latest_value_differences"].sum() == 0

matched = weekly.merge(
    monthly[["evaluation_date", "C_score"]],
    on="evaluation_date",
    validate="one_to_one",
)

assert len(matched) == 94

assert (
    matched["global_dollar_score"] - matched["C_score"]
).abs().max() <= .000001

assert len(episodes) == 6

assert episodes["episode_type"].value_counts().to_dict() == {
    "swap_watch": 3,
    "swap_material": 1,
    "fima_watch": 1,
    "global_score_50": 1,
}

assert len(forward) == 426

# Preserve the complete weekly archive inventory.

monthly_evidence = json.loads(
    Path(next(iter(evidence))).read_bytes()
)

cache = Path("data/global_dollar_funding_weekly_vintages")

cache_checksums = {}
reused = 0

for _, row in weekly.iterrows():

    cutoff = row["vintage_date"]

    symbols = ["central_bank_liquidity_swaps"]

    if row["fima_applicable"]:
        symbols.append("fima_repo")

    for symbol in symbols:

        existing = monthly_evidence["vintages"].get(
            cutoff, {}
        ).get(symbol)

        if existing is not None:
            reused += 1
            continue

        path = cache / f"{symbol}_{cutoff}.json"

        assert path.exists(), f"Missing evidence: {path}"

        cache_checksums[str(path)] = sha256(path)

assert reused == 173
assert len(cache_checksums) == 582


def outcome(sample, target, condition, horizon=8):

    result = forward.loc[
        (forward["sample"] == sample)
        & (forward["outcome"] == target)
        & (forward["condition"] == condition)
        & (forward["horizon_weeks"] == horizon)
    ]

    assert len(result) == 1

    r = result.iloc[0]

    return {
        "assessments": int(r["assessments"]),
        "positive_assessments": int(r["positive_assessments"]),
        "distinct_event_dates": int(r["distinct_event_dates"]),
        "event_rate_pct": float(r["event_rate_pct"]),
    }


manifest = {
    "factor": "Global Dollar Funding",

    "created_at": datetime.now(timezone.utc).isoformat(),

    "base_revision": subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip(),

    "factor_weight": .07,

    "swap_scoring_anchors": [
        [0, 0], [10, 25], [50, 50],
        [250, 85], [500, 100],
    ],

    "fima_scoring_anchors": [
        [0, 0], [5, 5], [25, 15],
    ],

    "maximum_fima_increment": 15,

    "fima_operational_date": "2020-04-06",

    "latest_source_comparisons": 2504,
    "latest_source_value_differences": 0,

    "monthly_assessments": 95,
    "original_available_assessments": 94,
    "original_scores_reproduced": 94,
    "monthly_vintage_comparisons": 696,
    "monthly_vintage_value_differences": 0,

    "local_vintage_repair": repair,

    "weekly_assessments": 410,
    "weekly_series_snapshots": 755,
    "weekly_reused_monthly_snapshots": reused,
    "weekly_additional_snapshots": len(cache_checksums),
    "weekly_vintage_comparisons": 3014,
    "weekly_vintage_value_differences": 0,
    "weekly_monthly_overlap": 94,

    "weekly_mean_score": float(
        weekly["global_dollar_score"].mean()
    ),

    "weekly_maximum_score": float(
        weekly["global_dollar_score"].max()
    ),

    "weekly_severity_counts": {
        str(k): int(v)
        for k, v in weekly["severity"].value_counts().items()
    },

    "distinct_swap_watch_onsets": 3,
    "distinct_material_swap_onsets": 1,
    "distinct_fima_watch_onsets": 1,

    "forward_research": {
        "swap_watch_baseline": outcome(
            "swap_full", "swap_watch", "Baseline"
        ),
        "persistent_swap_increases": outcome(
            "swap_full", "swap_watch",
            "Persistent swap increases"
        ),
        "overnight_funding_baseline": outcome(
            "swap_full", "overnight_funding", "Baseline"
        ),
        "persistent_swaps_overnight_funding": outcome(
            "swap_full", "overnight_funding",
            "Persistent swap increases"
        ),
    },

    "swap_persistence_weighted": False,
    "swap_acceleration_weighted": False,

    "historical_analogue_candidates": [
        "March 2020 systemic offshore dollar demand",
        "2020 prolonged swap balance runoff",
        "December 2020 renewed swap utilization",
        "October 2022 temporary swap demand",
        "March 2023 foreign-official FIMA utilization",
    ],

    "pending_research": [
        "Cross-currency basis spreads",
        "Facility utilization persistence and acceleration",
        "Pre-2019 standalone swap history",
        "Calendar and policy regime effects",
        "Distinguish active funding pressure from residual borrowing",
    ],

    "pending_operational_improvements": [
        "Verify facility availability at launch",
        "Separate missing supporting data from missing core data",
        "Release-aware freshness",
        "Verify historical vintage repair in production separately",
    ],

    "weekly_prior_day_vintages_retrieved": True,
    "full_daily_vintages_verified": False,
    "intraday_publication_verified": False,

    "early_warning_effectiveness_established": False,
    "out_of_sample_validation_completed": False,

    "scoring_methodology_changed": False,
    "production_model_changed": False,
    "research_only": True,

    "evidence_checksums": evidence,

    "report_checksums": {
        **reports,
        str(repair_path): sha256(repair_path),
    },

    "weekly_cache_checksums": cache_checksums,
}

path = Path(
    "reports/global_dollar_funding_manifest.json"
)

path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== GLOBAL DOLLAR FUNDING FREEZE VALIDATED ===")
print("Monthly assessments:", len(monthly))
print("Weekly assessments:", len(weekly))
print("Vintage comparisons:", 3014)
print("Forward research rows:", len(forward))
print("Episode rows:", len(episodes))
print("Additional archived snapshots:", len(cache_checksums))
print("Manifest:", path)
print("SHA256:", sha256(path))
print("Database writes: NONE")
print("Production changes: NONE")

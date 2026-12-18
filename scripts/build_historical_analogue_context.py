"""Build structured historical context for AI interpretation.

Research only. No AI calls, database writes or production changes.
"""

import hashlib
import json
import numpy as np
import pandas as pd

from pathlib import Path

R = Path("reports")

PANEL = R / "integrated_weekly_research_panel.csv"
QUERIES = R / "historical_analogue_walkforward_queries.csv"
MATCHES = R / "historical_analogue_walkforward_matches.csv"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert sha(PANEL) == (
    "aab03e8063fedc728e0c510a66e3127"
    "013205c758a55904ad839784845f131f5"
)

assert sha(QUERIES) == (
    "81f49721b9717ff7f0d223d1c0eb29b3"
    "c34603947203f60199e320b6371c4d2f"
)

assert sha(MATCHES) == (
    "c1ef46e7610aca3352dc68d2eeb55793"
    "efaab8c080a8e3fe66228908154a17aa"
)

x = pd.read_csv(PANEL).sort_values(
    "evaluation_date"
).reset_index(drop=True)

q = pd.read_csv(QUERIES)
m = pd.read_csv(MATCHES)

assert len(x) == len(q) == 410
assert x["evaluation_date"].is_unique
assert q["query_date"].is_unique

factors = [
    "funding_conditions",
    "system_liquidity",
    "repo_market_pressure",
    "treasury_intermediation",
    "treasury_market_activity",
    "commercial_paper",
    "bank_funding",
    "global_dollar_funding",
]

CLOSE_LIMIT = .10
ACCEPTANCE_LIMIT = .15
MIN_SUMMARY_MATCHES = 3

HORIZONS = [5, 10, 20, 60]

columns = [f"{f}_score" for f in factors]

changes = x[columns].diff(4)

valid_windows = (
    x[columns].notna().all(axis=1)
    .rolling(5).sum().eq(5)
    & x["commercial_paper__candidate_freshness_usable"]
      .eq(True).rolling(5).sum().eq(5)
)

assert valid_windows.sum() == 336

q = q.set_index("query_date")

lookup = x.set_index("evaluation_date")

def numeric(value):

    if pd.isna(value):
        return None

    value = float(value)

    assert np.isfinite(value)

    return round(value, 6)

def historical_match(row):

    day = str(row["analogue_date"])

    past = lookup.loc[day]

    return {
        "analogue_date": day,
        "distance": numeric(row["distance"]),

        "similarity": (
            "close"
            if row["distance"] <= CLOSE_LIMIT
            else "moderate"
        ),

        "level_distance":
            numeric(row["level_distance"]),

        "trajectory_distance":
            numeric(row["trajectory_distance"]),

        "factor_scores": {
            f: numeric(past[f"{f}_score"])
            for f in factors
        },

        "factor_level_gaps": {
            f: numeric(row[f"{f}_level_gap"])
            for f in factors
        },

        "factor_trajectory_gaps": {
            f: numeric(row[f"{f}_trajectory_gap"])
            for f in factors
        },

        "largest_level_difference": {
            "factor": row["largest_level_difference"],
            "absolute_gap":
                numeric(row["maximum_level_gap"]),
        },

        "largest_trajectory_difference": {
            "factor":
                row["largest_trajectory_difference"],
            "absolute_gap":
                numeric(row["maximum_trajectory_gap"]),
        },

        "calendar_context": {
            "query": row["query_calendar"],
            "analogue": row["analogue_calendar"],
        },

        "liquidity_buffer_billions":
            numeric(past["system_liquidity__D_proxy"]),

        "feature_start":
            str(row["analogue_feature_start"]),

        "outcome_end":
            str(row["analogue_outcome_end"]),

        "subsequent_outcomes": {
            str(h): {
                "peak_spread_bp":
                    numeric(row[f"peak_{h}obs"]),

                "persistent_10bp":
                    bool(row[f"persistent_{h}obs"]),

                "acute_25bp":
                    bool(row[f"acute_{h}obs"]),
            }
            for h in HORIZONS
        },
    }


contexts = []

for i, current in x.iterrows():

    day = str(current["evaluation_date"])

    retrieval = q.loc[day]

    candidates = m.loc[
        m["query_date"].eq(day)
    ].sort_values("rank")

    accepted = candidates.loc[
        candidates["distance"] <= ACCEPTANCE_LIMIT
    ]

    assert len(accepted) <= 5

    # Verify chronology and non-overlap again.

    for _, row in accepted.iterrows():

        assert pd.Timestamp(
            row["analogue_outcome_end"]
        ) < pd.Timestamp(
            row["query_feature_start"]
        )

    windows = accepted.sort_values(
        "analogue_feature_start"
    )

    for j in range(1, len(windows)):

        assert pd.Timestamp(
            windows.iloc[j-1]["analogue_outcome_end"]
        ) < pd.Timestamp(
            windows.iloc[j]["analogue_feature_start"]
        )

    analogues = [
        historical_match(row)
        for _, row in accepted.iterrows()
    ]

    close_count = sum(
        a["similarity"] == "close"
        for a in analogues
    )

    n = len(analogues)

    if retrieval["status"] in [
        "insufficient_history",
        "query_quality_insufficient",
    ]:

        status = retrieval["status"]

    elif n == 0:

        status = "no_acceptable_analogues"

    elif n < MIN_SUMMARY_MATCHES:

        status = "limited_historical_context"

    elif close_count >= MIN_SUMMARY_MATCHES:

        status = "close_historical_context"

    else:

        status = "moderate_historical_context"

    summary = None

    if n >= MIN_SUMMARY_MATCHES:

        summary = {}

        for h in HORIZONS:

            history = [
                a["subsequent_outcomes"][str(h)]
                for a in analogues
            ]

            peaks = [
                a["peak_spread_bp"]
                for a in history
            ]

            summary[str(h)] = {
                "historical_windows": n,
                "persistent_pressure_count": sum(
                    a["persistent_10bp"]
                    for a in history
                ),
                "acute_pressure_count": sum(
                    a["acute_25bp"]
                    for a in history
                ),
                "minimum_peak_spread_bp": min(peaks),
                "median_peak_spread_bp":
                    float(np.median(peaks)),
                "maximum_peak_spread_bp": max(peaks),
            }

    context = {
        "assessment_date": day,
        "research_only": True,

        "current_assessment": {
            "composite":
                numeric(current["research_composite_D"]),

            "factor_scores": {
                f: numeric(current[f"{f}_score"])
                for f in factors
            },

            "factor_changes_4w": {
                f: (
                    numeric(changes.loc[i, f"{f}_score"])
                    if valid_windows.iloc[i]
                    else None
                )
                for f in factors
            },

            "liquidity_buffer_billions":
                numeric(
                    current["system_liquidity__D_proxy"]
                ),

            "current_scores_complete":
                bool(current[columns].notna().all()),

            "current_CP_candidate_freshness_usable":
                bool(current[
                    "commercial_paper__candidate_freshness_usable"
                ]),

            "full_trajectory_window_usable":
                bool(valid_windows.iloc[i]),
        },

        "historical_context": {
            "status": status,

            "candidate_count":
                int(retrieval["candidate_count"]),

            "nearest_distance":
                numeric(retrieval["nearest_distance"]),

            "accepted_analogues": n,
            "close_analogues": close_count,

            "analogues": analogues,

            "historical_outcome_summary": summary,
        },

        "limitations": {
            "calibrated_forecast": False,
            "prospective_validation": False,
            "acute_prediction_supported": False,
            "peak_spread_prediction_supported": False,
            "monetary_policy_regime_compared": False,
            "full_intraday_PIT_verified": False,
            "similarity_thresholds_calibrated": False,
        },

        "interpretation_constraints": [
            "Distinguish current stress from vulnerability.",
            "Historical outcomes are not probabilities.",
            "Do not infer safety from absent historical events.",
            "Do not infer stress from unavailable analogues.",
            "Do not claim unsupported causal relationships.",
            "Retain material differences between analogues.",
            "Do not forecast acute spread magnitude.",
            "Distinguish missing data from normal conditions.",
        ],
    }

    contexts.append(context)


print("=== HISTORICAL CONTEXT COVERAGE ===")

status = pd.Series([
    c["historical_context"]["status"]
    for c in contexts
])

print(status.value_counts())

print("\n=== SELECTED HISTORICAL CONTEXTS ===")

for day in [
    "2019-08-30",
    "2020-03-27",
    "2023-03-17",
    "2023-07-07",
    "2025-08-15",
    "2025-10-31",
    "2026-01-02",
    "2026-11-13",
]:

    c = next(
        row for row in contexts
        if row["assessment_date"] == day
    )

    h = c["historical_context"]

    print(
        day,
        h["status"],
        "accepted:", h["accepted_analogues"],
        "close:", h["close_analogues"],
    )

    if h["historical_outcome_summary"]:

        print(
            "  60-observation summary:",
            h["historical_outcome_summary"]["60"],
        )


latest = contexts[-1]

print("\n=== LATEST HISTORICAL CONTEXT ===")

print(json.dumps(latest, indent=2, allow_nan=False))

out = R / "historical_analogue_context.jsonl"

with out.open("w") as f:

    for context in contexts:

        f.write(json.dumps(
            context,
            allow_nan=False,
        ) + "\n")

manifest = {
    "research_only": True,
    "assessments": len(contexts),
    "close_limit": CLOSE_LIMIT,
    "acceptance_limit": ACCEPTANCE_LIMIT,
    "minimum_matches_for_summary": MIN_SUMMARY_MATCHES,
    "status_counts": status.value_counts().to_dict(),
    "source_checksums": {
        str(p): sha(p)
        for p in (PANEL, QUERIES, MATCHES)
    },
    "context_sha256": sha(out),
    "production_changed": False,
    "AI_called": False,
}

path = R / "historical_analogue_context_manifest.json"

path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== CONTEXT GENERATION COMPLETE ===")
print("Report:", out)
print("SHA256:", sha(out))
print("Manifest:", path)
print("Database writes: NONE")
print("AI calls: NONE")
print("Production changes: NONE")

"""Chronological analogue evaluation.

Research only. No production or database changes.
No outcome-based optimization of similarity parameters.
"""

import hashlib
import json
import numpy as np
import pandas as pd

from pathlib import Path

R = Path("reports")

PANEL = R / "integrated_weekly_research_panel.csv"
DAILY = R / "funding_repo_daily_research.csv"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert sha(PANEL) == (
    "aab03e8063fedc728e0c510a66e3127"
    "013205c758a55904ad839784845f131f5"
)

x = pd.read_csv(
    PANEL, parse_dates=["evaluation_date"]
).sort_values(
    "evaluation_date"
).reset_index(drop=True).copy()

daily = pd.read_csv(
    DAILY,
    parse_dates=["evaluation_date", "funding_anchor"],
).sort_values("evaluation_date")

obs = daily.drop_duplicates(
    "funding_anchor", keep="first"
).reset_index(drop=True)

assert len(x) == 410
assert len(obs) == 1958
assert x["evaluation_date"].is_unique
assert obs["evaluation_date"].is_unique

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

columns = [f"{f}_score" for f in factors]

levels = x[columns].astype(float)
changes = levels.diff(4)

d = x["evaluation_date"]
start = d.shift(4)

values = levels.to_numpy()
observed = values[~np.isnan(values)]

assert np.isfinite(observed).all()
assert ((observed >= 0) & (observed <= 100)).all()

complete = levels.notna().all(axis=1)

cp = x[
    "commercial_paper__candidate_freshness_usable"
].eq(True)

valid = (
    complete.rolling(5).sum().eq(5)
    & cp.rolling(5).sum().eq(5)
    & changes.notna().all(axis=1)
)

assert valid.sum() == 336

HORIZONS = [5, 10, 20, 60]
LIMITS = [0.10, 0.15, 0.20]

TOP_K = 5
MIN_CANDIDATES = 20

print("=== FEATURE WINDOW QUALITY ===")
print("Eligible:", valid.sum())
print("Unavailable:", (~valid).sum())

print("\n=== MARCH 2023 QUALITY DIAGNOSTIC ===")

diagnostic = pd.DataFrame({
    "evaluation_date": d,
    "complete_scores": complete,
    "CP_usable": cp,
    "CP_additional_lag":
        x["commercial_paper__B_additional_lag_business_days"],
    "valid_five_week_window": valid,
})

print(diagnostic.loc[
    d.between("2023-02-10", "2023-04-14")
].to_string(index=False))


# ===================================================
# OUTCOMES: SEPARATE FROM SIMILARITY CALCULATION
# ===================================================

outcomes = {}

for i, assessment in enumerate(d):

    future = obs.loc[
        obs["evaluation_date"] > assessment
    ].head(60)

    result = {}

    for h in HORIZONS:

        if len(future) < h:
            continue

        window = future.head(h)
        s = window["funding_spread_bp"]

        result[h] = {
            "end": window["evaluation_date"].iloc[-1],
            "peak": float(s.max()),
            "persistent": bool(
                s.ge(10).rolling(2).sum().eq(2).any()
            ),
            "acute": bool(s.ge(25).any()),
        }

    outcomes[i] = result


def nonoverlapping(ranked):

    selected = []

    for i in ranked:

        i = int(i)

        if any(
            start.iloc[i] <= outcomes[j][60]["end"]
            and start.iloc[j] <= outcomes[i][60]["end"]
            for j in selected
        ):
            continue

        selected.append(i)

        if len(selected) == TOP_K:
            break

    return selected


def calendar_label(day):

    end = day + pd.offsets.MonthEnd(0)

    if (end-day).days <= 3:

        if day.month == 12:
            return "year_end"

        if day.month in (3, 6, 9):
            return "quarter_end"

        return "month_end"

    if day.day <= 3:
        return "month_start"

    return "other"


# ===================================================
# ALL HISTORICAL QUERIES
# ===================================================

queries = []
matches = []
evaluation = []

for q in x.index:

    row = {
        "query_date": d.iloc[q],
        "quality_eligible": bool(valid.iloc[q]),
        "candidate_count": 0,
        "selected_count": 0,
    }

    if not valid.iloc[q]:

        row["status"] = "query_quality_insufficient"

        queries.append(row)
        continue

    candidates = [
        i for i in x.index
        if valid.iloc[i]
        and 60 in outcomes[i]
        and outcomes[i][60]["end"] < start.iloc[q]
    ]

    row["candidate_count"] = len(candidates)

    if len(candidates) < MIN_CANDIDATES:

        row["status"] = "insufficient_history"

        queries.append(row)
        continue

    level_gap = levels.loc[candidates] - levels.iloc[q]

    change_gap = changes.loc[candidates] - changes.iloc[q]

    level_distance = np.sqrt(
        (level_gap / 100).pow(2).mean(axis=1)
    )

    change_distance = np.sqrt(
        (change_gap / 100).pow(2).mean(axis=1)
    )

    distance = (
        .70 * level_distance
        + .30 * change_distance
    )

    ranked = distance.sort_values(kind="stable")

    selected = nonoverlapping(ranked.index)

    row["selected_count"] = len(selected)

    row["status"] = (
        "complete_retrieval"
        if len(selected) == TOP_K
        else "limited_nonoverlapping_history"
    )

    row["nearest_distance"] = float(ranked.iloc[0])

    row["furthest_selected_distance"] = float(
        distance.loc[selected].max()
    )

    row["query_composite"] = x.loc[
        q, "research_composite_D"
    ]

    row["query_calendar"] = calendar_label(d.iloc[q])

    for limit in LIMITS:

        row[f"matches_within_{limit:.2f}"] = sum(
            distance.loc[i] <= limit
            for i in selected
        )

    queries.append(row)

    for rank, i in enumerate(selected, start=1):

        assert outcomes[i][60]["end"] < start.iloc[q]

        lg = level_gap.loc[i].abs()
        cg = change_gap.loc[i].abs()

        match = {
            "query_date": d.iloc[q],
            "analogue_date": d.iloc[i],
            "rank": rank,
            "distance": float(distance.loc[i]),
            "level_distance": float(level_distance.loc[i]),
            "trajectory_distance":
                float(change_distance.loc[i]),
            "maximum_level_gap": float(lg.max()),
            "largest_level_difference":
                lg.idxmax().removesuffix("_score"),
            "maximum_trajectory_gap": float(cg.max()),
            "largest_trajectory_difference":
                cg.idxmax().removesuffix("_score"),
            "query_calendar": calendar_label(d.iloc[q]),
            "analogue_calendar": calendar_label(d.iloc[i]),
            "analogue_feature_start": start.iloc[i],
            "analogue_outcome_end": outcomes[i][60]["end"],
            "query_feature_start": start.iloc[q],
        }

        for f, c in zip(factors, columns):

            match[f"{f}_level_gap"] = float(
                level_gap.loc[i, c]
            )

            match[f"{f}_trajectory_gap"] = float(
                change_gap.loc[i, c]
            )

        for h in HORIZONS:

            for key in ["peak", "persistent", "acute"]:

                match[f"{key}_{h}obs"] = outcomes[i][h][key]

        matches.append(match)

    # A simple chronological benchmark:
    # select the most recent eligible nonoverlapping
    # historical windows, regardless of similarity.

    recent = nonoverlapping(
        sorted(candidates, reverse=True)
    )

    strategies = {
        "nearest_unrestricted": selected,
        "recent_history_baseline": recent,
    }

    for limit in LIMITS:

        strategies[f"distance_le_{limit:.2f}"] = [
            i for i in selected
            if distance.loc[i] <= limit
        ]

    for strategy, indices in strategies.items():

        # Require at least three historical windows
        # to summarize subsequent outcomes.

        if len(indices) < 3:
            continue

        for h in HORIZONS:

            if h not in outcomes[q]:
                continue

            historical = [
                outcomes[i][h] for i in indices
            ]

            actual = outcomes[q][h]

            persistent_fraction = np.mean([
                o["persistent"] for o in historical
            ])

            acute_fraction = np.mean([
                o["acute"] for o in historical
            ])

            median_peak = np.median([
                o["peak"] for o in historical
            ])

            evaluation.append({
                "query_date": d.iloc[q],
                "strategy": strategy,
                "horizon_observations": h,
                "analogues": len(indices),
                "historical_persistent_fraction":
                    persistent_fraction,
                "historical_acute_fraction":
                    acute_fraction,
                "historical_median_peak_bp": median_peak,
                "actual_persistent": actual["persistent"],
                "actual_acute": actual["acute"],
                "actual_peak_bp": actual["peak"],
                "actual_outcome_end": actual["end"],
                "persistent_squared_error": (
                    persistent_fraction
                    - int(actual["persistent"])
                )**2,
                "acute_squared_error": (
                    acute_fraction
                    - int(actual["acute"])
                )**2,
                "peak_absolute_error": abs(
                    median_peak-actual["peak"]
                ),
                "research_only": True,
            })


qdf = pd.DataFrame(queries)
mdf = pd.DataFrame(matches)
edf = pd.DataFrame(evaluation)

print("\n=== CHRONOLOGICAL RETRIEVAL COVERAGE ===")

print(qdf["status"].value_counts())

print("\n=== NEAREST DISTANCE DISTRIBUTION ===")

print(qdf["nearest_distance"].describe(
    percentiles=[.10, .25, .50, .75, .90, .95]
))

print("\n=== PROVISIONAL SIMILARITY LIMITS ===")

for limit in LIMITS:

    c = f"matches_within_{limit:.2f}"

    print("\nLimit:", limit)

    print(qdf[c].value_counts(
        dropna=False
    ).sort_index())

    print("Queries with >=3 acceptable matches:",
          qdf[c].ge(3).sum())

print("\n=== LEAST COMPARABLE CONFIGURATIONS ===")

print(qdf.nlargest(15, "nearest_distance")[[
    "query_date",
    "candidate_count",
    "nearest_distance",
    "query_composite",
]].to_string(index=False))


# ===================================================
# PAIRED EVALUATION AGAINST BASELINE
# ===================================================

comparison = []

for strategy in edf["strategy"].unique():

    if strategy == "recent_history_baseline":
        continue

    for h in HORIZONS:

        a = edf.loc[
            (edf["strategy"] == strategy)
            & (edf["horizon_observations"] == h)
        ]

        b = edf.loc[
            (edf["strategy"] == "recent_history_baseline")
            & (edf["horizon_observations"] == h)
        ]

        paired = a.merge(
            b,
            on="query_date",
            suffixes=("_analogue", "_baseline"),
            validate="one_to_one",
        )

        if paired.empty:
            continue

        for metric in [
            "persistent_squared_error",
            "acute_squared_error",
            "peak_absolute_error",
        ]:

            analogue = paired[
                f"{metric}_analogue"
            ].mean()

            baseline = paired[
                f"{metric}_baseline"
            ].mean()

            comparison.append({
                "strategy": strategy,
                "horizon_observations": h,
                "metric": metric,
                "paired_queries": len(paired),
                "analogue_error": analogue,
                "baseline_error": baseline,
                "error_difference": analogue-baseline,
            })

cdf = pd.DataFrame(comparison)

print("\n=== PAIRED HISTORICAL EVALUATION ===")
print("Lower error is better.")

print(cdf.round(4).to_string(index=False))

print("\n=== LATEST QUERY: FACTOR DIFFERENCES ===")

latest = mdf["query_date"].max()

print(mdf.loc[
    mdf["query_date"].eq(latest),
    [
        "analogue_date",
        "distance",
        "maximum_level_gap",
        "largest_level_difference",
        "maximum_trajectory_gap",
        "largest_trajectory_difference",
        "peak_60obs",
    ],
].to_string(index=False))

outputs = {
    "historical_analogue_walkforward_queries.csv": qdf,
    "historical_analogue_walkforward_matches.csv": mdf,
    "historical_analogue_walkforward_evaluation.csv": edf,
    "historical_analogue_walkforward_comparison.csv": cdf,
}

checksums = {}

for filename, frame in outputs.items():

    path = R / filename

    frame.to_csv(path, index=False)

    checksums[str(path)] = sha(path)

    print("\nReport:", path)
    print("SHA256:", checksums[str(path)])

manifest = {
    "research_only": True,
    "production_changed": False,
    "independent_prospective_validation": False,
    "similarity_parameters_optimized": False,
    "level_weight": .70,
    "trajectory_weight": .30,
    "provisional_distance_limits": LIMITS,
    "minimum_analogues_for_summary": 3,
    "chronological_embargo": True,
    "nonoverlapping_analogue_windows": True,
    "full_intraday_PIT_verified": False,
    "evaluation_queries_overlap": True,
    "source_checksums": {
        str(PANEL): sha(PANEL),
        str(DAILY): sha(DAILY),
    },
    "report_checksums": checksums,
}

path = R / "historical_analogue_walkforward_manifest.json"

path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\nManifest:", path)
print("Database writes: NONE")
print("Production changes: NONE")

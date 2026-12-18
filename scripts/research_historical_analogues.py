"""Chronological historical analogue prototype.

Research only. Fixed, unoptimized similarity parameters.
No production or database modifications.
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
    PANEL,
    parse_dates=["evaluation_date"],
).sort_values(
    "evaluation_date"
).reset_index(drop=True).copy()

daily = pd.read_csv(
    DAILY,
    parse_dates=["evaluation_date", "funding_anchor"],
).sort_values("evaluation_date")

obs = daily.drop_duplicates(
    "funding_anchor",
    keep="first",
).reset_index(drop=True)

assert len(x) == 410
assert len(obs) == 1958
assert x["evaluation_date"].is_unique
assert obs["evaluation_date"].is_unique

FACTORS = [
    "funding_conditions",
    "system_liquidity",
    "repo_market_pressure",
    "treasury_intermediation",
    "treasury_market_activity",
    "commercial_paper",
    "bank_funding",
    "global_dollar_funding",
]

columns = [f"{f}_score" for f in FACTORS]

levels = x[columns].astype(float)

dates = x["evaluation_date"]

# Four-week changes in the historical information state.

changes = levels.diff(4)

valid_history = (
    levels.notna().all(axis=1)
    .rolling(5).sum().eq(5)
)

cp_usable = x[
    "commercial_paper__candidate_freshness_usable"
].eq(True)

valid_quality_history = (
    cp_usable.rolling(5).sum().eq(5)
)

valid = (
    valid_history
    & valid_quality_history
    & changes.notna().all(axis=1)
)

trajectory_start = dates.shift(4)

assert levels.stack().dropna().between(0, 100).all()
assert np.isfinite(levels.stack().dropna()).all()

LEVEL_WEIGHT = .70
TRAJECTORY_WEIGHT = .30

HORIZONS = [5, 10, 20, 60]

TOP_K = 5
MIN_CANDIDATES = 20

# Outcome information is constructed separately.

outcomes = {}

for i, assessment in enumerate(dates):

    future = obs.loc[
        obs["evaluation_date"] > assessment
    ].head(max(HORIZONS))

    if len(future) < max(HORIZONS):
        continue

    row = {
        "outcome_start": future[
            "evaluation_date"
        ].iloc[0],

        "outcome_end": future[
            "evaluation_date"
        ].iloc[-1],
    }

    for h in HORIZONS:

        window = future.head(h)

        s = window["funding_spread_bp"]

        row[f"peak_spread_{h}obs_bp"] = float(
            s.max()
        )

        row[f"mean_spread_{h}obs_bp"] = float(
            s.mean()
        )

        row[f"end_spread_{h}obs_bp"] = float(
            s.iloc[-1]
        )

        row[f"peak_funding_score_{h}obs"] = float(
            window["funding_score"].max()
        )

        row[f"persistent_10bp_{h}obs"] = bool(
            s.ge(10).rolling(2).sum().eq(2).any()
        )

        row[f"acute_25bp_{h}obs"] = bool(
            s.ge(25).any()
        )

    outcomes[i] = row


def calendar_label(day):

    end = day + pd.offsets.MonthEnd(0)

    if (end-day).days <= 3:

        if day.month == 12:
            return "year_end"

        if day.month in (3,6,9):
            return "quarter_end"

        return "month_end"

    if day.day <= 3:
        return "month_start"

    return "other"


def search(query_index):

    query_date = dates.iloc[query_index]

    if not valid.iloc[query_index]:
        return "query_quality_insufficient", [], 0

    candidates = [
        i for i in outcomes
        if valid.iloc[i]
        and dates.iloc[i] < query_date
        and outcomes[i]["outcome_end"]
            < trajectory_start.iloc[query_index]
    ]

    if len(candidates) < MIN_CANDIDATES:
        return "insufficient_history", [], len(candidates)

    # Equal factor weights for similarity.
    # Fixed score scale avoids future-fitted normalization.

    level_distance = np.sqrt(
        (
            (
                levels.loc[candidates]
                - levels.iloc[query_index]
            ) / 100
        ).pow(2).mean(axis=1)
    )

    trajectory_distance = np.sqrt(
        (
            (
                changes.loc[candidates]
                - changes.iloc[query_index]
            ) / 100
        ).pow(2).mean(axis=1)
    )

    distance = (
        LEVEL_WEIGHT * level_distance
        + TRAJECTORY_WEIGHT * trajectory_distance
    )

    ranked = distance.sort_values(
        kind="stable"
    )

    selected = []

    for i, value in ranked.items():

        # Avoid overlapping feature/outcome windows
        # among the selected historical analogues.

        start = trajectory_start.iloc[i]

        end = outcomes[i]["outcome_end"]

        overlaps = any(
            start <= outcomes[j]["outcome_end"]
            and trajectory_start.iloc[j] <= end
            for j in selected
        )

        if overlaps:
            continue

        selected.append(i)

        if len(selected) == TOP_K:
            break

    results = []

    for rank, i in enumerate(selected, start=1):

        assert outcomes[i]["outcome_end"] < (
            trajectory_start.iloc[query_index]
        )

        row = {
            "query_date": query_date,
            "analogue_date": dates.iloc[i],
            "rank": rank,

            "distance": float(distance.loc[i]),
            "level_distance": float(
                level_distance.loc[i]
            ),
            "trajectory_distance": float(
                trajectory_distance.loc[i]
            ),

            "query_calendar": calendar_label(
                query_date
            ),
            "analogue_calendar": calendar_label(
                dates.iloc[i]
            ),

            "analogue_composite_D": float(
                x.loc[i, "research_composite_D"]
            ),

            **outcomes[i],
        }

        for factor, column in zip(FACTORS, columns):

            row[f"query_{factor}"] = float(
                levels.loc[query_index, column]
            )

            row[f"analogue_{factor}"] = float(
                levels.loc[i, column]
            )

            row[f"query_{factor}_change_4w"] = float(
                changes.loc[query_index, column]
            )

            row[f"analogue_{factor}_change_4w"] = float(
                changes.loc[i, column]
            )

        results.append(row)

    status = (
        "complete_retrieval"
        if len(results) == TOP_K
        else "limited_nonoverlapping_history"
    )

    return status, results, len(candidates)


# Chronological historical queries, including quiet,
# deteriorating, acute and recovery configurations.

QUERY_DATES = [
    "2019-08-30",
    "2020-03-13",
    "2020-03-27",
    "2021-06-11",
    "2022-10-07",
    "2023-03-17",
    "2023-07-07",
    "2024-09-27",
    "2025-08-15",
    "2025-10-31",
    "2026-01-02",
    "2026-11-13",
]

queries = []
matches = []

print("=== HISTORICAL ANALOGUE PROTOTYPE ===")
print("Historical weekly rows:", len(x))
print("Quality-eligible feature windows:", valid.sum())

for requested in QUERY_DATES:

    idx = x.index[
        dates.eq(pd.Timestamp(requested))
    ]

    if not len(idx):

        queries.append({
            "query_date": requested,
            "status": "assessment_not_found",
            "candidate_count": 0,
            "selected_count": 0,
        })

        continue

    i = idx[0]

    status, rows, count = search(i)

    queries.append({
        "query_date": requested,
        "status": status,
        "candidate_count": count,
        "selected_count": len(rows),
    })

    matches.extend(rows)

    print("\nQuery:", requested)
    print("Status:", status)
    print("Eligible candidates:", count)

    if not rows:
        continue

    result = pd.DataFrame(rows)

    print(result[[
        "analogue_date",
        "distance",
        "level_distance",
        "trajectory_distance",
        "analogue_composite_D",
        "peak_spread_5obs_bp",
        "peak_spread_20obs_bp",
        "peak_spread_60obs_bp",
        "persistent_10bp_60obs",
        "acute_25bp_60obs",
    ]].round(3).to_string(index=False))

outputs = {
    "historical_analogue_queries.csv":
        pd.DataFrame(queries),

    "historical_analogue_matches.csv":
        pd.DataFrame(matches),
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
    "predictive_validity_established": False,

    "level_weight": LEVEL_WEIGHT,
    "trajectory_weight": TRAJECTORY_WEIGHT,
    "equal_factor_similarity_weights": True,

    "outcome_horizons": HORIZONS,
    "minimum_candidates": MIN_CANDIDATES,
    "requested_analogues": TOP_K,

    "chronological_outcome_embargo": True,
    "nonoverlapping_selected_windows": True,

    "calendar_used_in_ranking": False,
    "policy_regime_used_in_ranking": False,
    "similarity_threshold_calibrated": False,
    "full_intraday_PIT_verified": False,

    "source_checksums": {
        str(p): sha(p)
        for p in (PANEL, DAILY)
    },

    "report_checksums": checksums,
}

path = R / "historical_analogue_manifest.json"

path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\nManifest:", path)
print("Database writes: NONE")
print("Production changes: NONE")

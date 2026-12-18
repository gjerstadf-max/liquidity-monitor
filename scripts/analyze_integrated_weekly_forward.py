"""Integrated liquidity vulnerability research.

Exploratory historical analysis.
No production model changes or database writes.
"""

import hashlib
import pandas as pd
import numpy as np

from pathlib import Path

R = Path("reports")

PATH = R / "integrated_weekly_research_panel.csv"

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "aab03e8063fedc728e0c510a66e3127"
    "013205c758a55904ad839784845f131f5"
)

x = pd.read_csv(PATH)

x["evaluation_date"] = pd.to_datetime(
    x["evaluation_date"]
)

x = x.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(x) == 410
assert x["evaluation_date"].is_unique

d = x["evaluation_date"]

daily = pd.read_csv(
    R / "funding_repo_daily_research.csv"
)

daily["evaluation_date"] = pd.to_datetime(
    daily["evaluation_date"]
)

daily = daily.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(daily) == 1969
assert daily["evaluation_date"].is_unique
assert set(d) <= set(daily["evaluation_date"])

lookup = daily.set_index("evaluation_date")

# Preserve the repo dimensions that exclude
# the direct funding spread component.

x["repo_internal_only_score"] = d.map(
    lookup["repo_internal_only"]
)

assert np.allclose(
    x["funding_conditions_score"],
    d.map(lookup["funding_score"]),
    rtol=0,
    atol=1e-8,
)

F = x["funding_conditions_score"]
S = x["system_liquidity_score"]
B = x["system_liquidity__B_score"]
RMP = x["repo_market_pressure_score"]
RI = x["repo_internal_only_score"]
TI = x["treasury_intermediation_score"]
TA = x["treasury_market_activity_score"]
C = x["research_composite_D"]
CB = x["research_composite_B"]

complete = x["all_eight_factors_available"].eq(True)

cp_usable = x[
    "commercial_paper__candidate_freshness_usable"
].eq(True)

assert complete.sum() == 408
assert (complete & cp_usable).sum() == 390

# Verify that consecutive rows represent
# consecutive ISO calendar weeks.

week = d - pd.to_timedelta(
    d.dt.weekday, unit="D"
)

assert week.diff().dropna().dt.days.eq(7).all()

# Trajectories measure changes in the
# published information state at each assessment.
# They are not within-vintage economic changes.

features = pd.DataFrame(index=x.index)

series = {
    "system_D": S,
    "system_B": B,
    "composite_D": C,
    "composite_B": CB,
    "funding": F,
    "repo": RMP,
    "repo_internal": RI,
    "treasury_intermediation": TI,
    "treasury_activity": TA,
}

for name, values in series.items():

    for h in (1, 4, 13):

        valid_window = (
            values.notna()
            .rolling(h+1)
            .sum() == h+1
        )

        features[f"{name}_change_{h}w"] = (
            values.diff(h).where(valid_window)
        )

    features[f"{name}_acceleration_4w"] = (
        features[f"{name}_change_4w"]
        - features[f"{name}_change_4w"].shift(4)
    )

x = pd.concat([x, features], axis=1)

# Distinct overnight stress onsets.

f = daily["funding_score"]

onset = (
    (f >= 50)
    & (f.shift(-1) >= 50)
    & (f.shift(1) < 50)
)

events = daily.loc[
    onset, ["evaluation_date", "funding_score"]
].copy()

events["confirmation_date"] = (
    daily["evaluation_date"].shift(-1).loc[onset]
)

events["funding_anchor"] = daily.loc[
    onset, "funding_anchor"
]

events = events.rename(
    columns={"evaluation_date": "event_date"}
)

print("=== DISTINCT OVERNIGHT FUNDING ONSETS ===")
print(events.to_string(index=False))

# Require five consecutive calm daily assessments
# including the current assessment.

calm = dict(zip(
    daily["evaluation_date"],
    (f < 50).rolling(5).sum() == 5,
))

calm_now = d.map(calm).fillna(False)

full_followup = d.shift(-8).notna()

# Common sample for level and trajectory comparisons.

trajectory_ready = (
    x["system_D_change_4w"].notna()
    & x["system_B_change_4w"].notna()
    & x["composite_D_change_4w"].notna()
    & x["composite_B_change_4w"].notna()
    & RI.notna()
)

eligible = (
    complete
    & cp_usable
    & calm_now
    & full_followup
    & trajectory_ready
)

print("\n=== MATCHED RESEARCH SAMPLE ===")
print("Complete assessments:", complete.sum())
print("Complete and CP usable:",
      (complete & cp_usable).sum())
print("Calm eligible forecast origins:", eligible.sum())

# Fixed exploratory conditions.
# These are not proposed production thresholds.

conditions = {

    "Baseline":
        pd.Series(True, index=x.index),

    "Funding score >=25":
        F >= 25,

    "System D >=50":
        S >= 50,

    "System B >=50":
        B >= 50,

    "System D >=75":
        S >= 75,

    "System B >=75":
        B >= 75,

    "System D rising >=20 points in 4w":
        x["system_D_change_4w"] >= 20,

    "System B rising >=20 points in 4w":
        x["system_B_change_4w"] >= 20,

    "System D >=40 and rising >=20 in 4w":
        (S >= 40)
        & (x["system_D_change_4w"] >= 20),

    "System B >=40 and rising >=20 in 4w":
        (B >= 40)
        & (x["system_B_change_4w"] >= 20),

    "System D >=50 and repo internal >=40":
        (S >= 50) & (RI >= 40),

    "System B >=50 and repo internal >=40":
        (B >= 50) & (RI >= 40),

    "System D >=50 and TI >=25":
        (S >= 50) & (TI >= 25),

    "System B >=50 and TI >=25":
        (B >= 50) & (TI >= 25),

    "System D >=50 and Treasury activity >=50":
        (S >= 50) & (TA >= 50),

    "System D >=50 and TI >=25 and repo internal >=40":
        (S >= 50) & (TI >= 25) & (RI >= 40),

    "Composite D >=20":
        C >= 20,

    "Composite B >=20":
        CB >= 20,

    "Composite D rising >=10 points in 4w":
        x["composite_D_change_4w"] >= 10,

    "Composite B rising >=10 points in 4w":
        x["composite_B_change_4w"] >= 10,

    "At least two factors >=50":
        x["factor_count_ge_50"] >= 2,

    "Treasury activity and intermediation >=50":
        (TA >= 50) & (TI >= 50),
}

# Compare the same conditions in three samples.
# Period splits are descriptive, not independent
# out-of-sample validation.

samples = {
    "All": eligible,

    "2019-2022": eligible & (d.dt.year <= 2022),

    "2023-2026": eligible & (d.dt.year >= 2023),
}

results = []
details = []

for sample_name, sample in samples.items():

    for name, condition in conditions.items():

        origins = x.index[sample & condition]

        for h in (2, 4, 8):

            hits = {}

            for i in origins:

                start = d.iloc[i]
                end = d.iloc[i+h]

                matched = events.loc[
                    (events["event_date"] > start)
                    & (events["confirmation_date"] <= end)
                ]

                hits[i] = matched["event_date"].tolist()

            n = len(origins)

            positive = sum(
                bool(v) for v in hits.values()
            )

            distinct = sorted({
                e
                for dates in hits.values()
                for e in dates
            })

            results.append({
                "sample": sample_name,
                "condition": name,
                "horizon_weeks": h,
                "assessments": n,
                "positive_assessments": positive,
                "no_event_assessments": n-positive,
                "event_rate_pct":
                    100*positive/n if n else None,
                "distinct_event_dates": len(distinct),
                "research_only": True,
                "out_of_sample_validated": False,
            })

            for event_date in distinct:

                preceding = [
                    i for i, dates in hits.items()
                    if event_date in dates
                ]

                earliest = min(d.iloc[i] for i in preceding)

                details.append({
                    "sample": sample_name,
                    "condition": name,
                    "horizon_weeks": h,
                    "event_date": str(event_date.date()),
                    "earliest_signal_date":
                        str(earliest.date()),
                    "maximum_lead_calendar_days":
                        (event_date-earliest).days,
                    "preceding_signal_assessments":
                        len(preceding),
                })

summary = pd.DataFrame(results)

print("\n=== FULL-SAMPLE FORWARD EVENT FREQUENCIES ===")

overall = summary.loc[
    summary["sample"] == "All"
]

print(overall.pivot(
    index=["condition", "assessments"],
    columns="horizon_weeks",
    values="event_rate_pct",
).round(2).to_string())

print("\n=== EIGHT-WEEK OUTCOME COUNTS ===")

print(overall.loc[
    overall["horizon_weeks"] == 8,
    [
        "condition",
        "assessments",
        "positive_assessments",
        "no_event_assessments",
        "distinct_event_dates",
    ],
].to_string(index=False))

print("\n=== PERIOD SENSITIVITY: FOUR WEEKS ===")

print(summary.loc[
    summary["horizon_weeks"] == 4
].pivot(
    index="condition",
    columns="sample",
    values="event_rate_pct",
).round(2).to_string())

print("\n=== PRE-SEPTEMBER 2019 CONFIGURATION ===")

columns = [
    "evaluation_date",
    "funding_conditions_score",
    "system_liquidity_score",
    "system_liquidity__B_score",
    "system_D_change_4w",
    "repo_internal_only_score",
    "treasury_intermediation_score",
    "treasury_market_activity_score",
    "research_composite_D",
    "research_composite_B",
]

print(x.loc[
    d.between("2019-07-01", "2019-09-20"),
    columns,
].round(3).to_string(index=False))

print("\n=== 2023 LIQUIDITY CONTRACTION ===")

print(x.loc[
    d.between("2023-06-01", "2023-10-31"),
    columns,
].round(3).to_string(index=False))

x["eligible_early_warning_origin"] = eligible

# Store outcomes separately from predictor data.

outputs = {
    "integrated_weekly_trajectory_research.csv": x,

    "integrated_weekly_forward_outcomes.csv":
        summary,

    "integrated_weekly_forward_event_details.csv":
        pd.DataFrame(details),

    "integrated_funding_onsets.csv":
        events,
}

for filename, frame in outputs.items():

    path = Path("reports") / filename

    frame.to_csv(path, index=False)

    print("\nReport:", path)

    print("SHA256:", hashlib.sha256(
        path.read_bytes()
    ).hexdigest())

print("\nDatabase writes: NONE")
print("Production changes: NONE")

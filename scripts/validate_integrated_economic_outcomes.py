"""Economic funding outcomes and episode-aware validation."""

import hashlib
import numpy as np
import pandas as pd

from pathlib import Path

R = Path("reports")

PATH = R / "integrated_weekly_trajectory_research.csv"

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "f39bd9e66904282baaf966e5103914d"
    "0daa0455d3d867f535e33fae4205a0eef"
)

x = pd.read_csv(PATH)

daily = pd.read_csv(
    R / "funding_repo_daily_research.csv"
)

for frame in (x, daily):
    frame["evaluation_date"] = pd.to_datetime(
        frame["evaluation_date"]
    )

x = x.sort_values(
    "evaluation_date"
).reset_index(drop=True).copy()

daily = daily.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(x) == 410
assert len(daily) == 1969

daily["funding_anchor"] = pd.to_datetime(
    daily["funding_anchor"]
)

assert daily["funding_anchor"].notna().all()
assert daily["funding_spread_bp"].notna().all()

d = x["evaluation_date"]

# =====================================================
# DISTINCT UNDERLYING OBSERVATIONS
# =====================================================

duplicates = daily.loc[
    daily["funding_anchor"].duplicated(keep=False)
]

print("=== REPEATED OBSERVATIONS ===")

print(duplicates[[
    "evaluation_date",
    "funding_anchor",
    "funding_spread_bp",
    "funding_score",
]].to_string(index=False))

print("Repeated observation dates:",
      daily["funding_anchor"].duplicated().sum())

# Preserve the first assessment at which each underlying
# observation was available. Never use a later reading
# to replace the first historical information state.

obs = daily.drop_duplicates(
    "funding_anchor",
    keep="first",
).reset_index(drop=True).copy()

assert obs["funding_anchor"].is_monotonic_increasing
assert obs["evaluation_date"].is_monotonic_increasing

print("Distinct observations:", len(obs))

# =====================================================
# CALENDAR DIAGNOSTICS
# =====================================================

a = obs["funding_anchor"]

month = a.dt.to_period("M")

month_start = month.dt.to_timestamp()

month_end = a + pd.offsets.MonthEnd(0)

obs["calendar_adjacent"] = (
    (a-month_start).dt.days.lt(3)
    | (month_end-a).dt.days.lt(3)
)

# Observed transaction-day proximity.
# Not an independently verified business-day calendar.

first_rank = obs.groupby(month).cumcount()

last_rank = (
    obs.groupby(month)["funding_anchor"]
    .transform("size") - first_rank - 1
)

first_date = obs.groupby(month)[
    "funding_anchor"
].transform("min")

last_date = obs.groupby(month)[
    "funding_anchor"
].transform("max")

# Avoid marking the truncated first or final sample
# month as a genuine month boundary.

first_covered = (
    first_date-month_start
).dt.days.le(7)

last_covered = (
    month_end-last_date
).dt.days.le(7)

obs["transaction_calendar_adjacent"] = (
    (first_rank.lt(3) & first_covered)
    | (last_rank.lt(3) & last_covered)
)

spread = obs["funding_spread_bp"]

# =====================================================
# ECONOMIC EPISODE DEFINITIONS
# =====================================================

definitions = {
    "elevated_6bp": (6, 2),
    "material_10bp": (10, 1),
    "persistent_10bp": (10, 2),
    "severe_15bp": (15, 1),
    "acute_25bp": (25, 1),
}

GAP = 10


def build_episodes(label, threshold, minimum_run):

    mask = spread.ge(threshold).to_numpy()

    indices = np.flatnonzero(mask)

    if not len(indices):
        return []

    runs = np.split(
        indices,
        np.where(np.diff(indices) > 1)[0]+1,
    )

    clusters = []

    for run in runs:

        if not clusters:
            clusters.append([run])
            continue

        gap = (
            run[0] - clusters[-1][-1][-1] - 1
        )

        if gap < GAP:
            clusters[-1].append(run)
        else:
            clusters.append([run])

    results = []

    for cluster in clusters:

        qualifying = [
            r for r in cluster
            if len(r) >= minimum_run
        ]

        if not qualifying:
            continue

        first = qualifying[0]

        i = int(first[0])
        confirmed = int(first[minimum_run-1])
        last = int(cluster[-1][-1])

        block = obs.iloc[i:last+1]

        elevated = block.loc[
            block["funding_spread_bp"] >= threshold
        ]

        off_calendar = elevated.loc[
            ~elevated["transaction_calendar_adjacent"]
        ]

        peak = block.loc[
            block["funding_spread_bp"].idxmax()
        ]

        results.append({
            "outcome": label,
            "threshold_bp": threshold,
            "minimum_run": minimum_run,

            "event_date":
                obs.loc[i, "evaluation_date"],

            "confirmation_date":
                obs.loc[confirmed, "evaluation_date"],

            "observation_date":
                obs.loc[i, "funding_anchor"],

            "last_elevated_date":
                obs.loc[last, "evaluation_date"],

            "calendar_adjacent_onset":
                bool(obs.loc[i, "calendar_adjacent"]),

            "transaction_calendar_adjacent_onset":
                bool(obs.loc[i,
                    "transaction_calendar_adjacent"]),

            "elevated_observations": len(elevated),

            "off_calendar_elevated_observations":
                len(off_calendar),

            "peak_spread_bp":
                peak["funding_spread_bp"],

            "peak_date":
                peak["evaluation_date"],

            "first_off_calendar_elevation":
                off_calendar["evaluation_date"].min(),

            "research_only": True,
        })

    return results


records = []

for label, (threshold, minimum_run) in definitions.items():
    records.extend(
        build_episodes(label, threshold, minimum_run)
    )

episodes = pd.DataFrame(records)

print("\n=== ECONOMIC EPISODE COUNTS ===")

print(episodes.groupby("outcome").agg(
    episodes=("event_date", "size"),
    calendar_onsets=("calendar_adjacent_onset", "sum"),
    transaction_calendar_onsets=(
        "transaction_calendar_adjacent_onset", "sum"
    ),
    median_peak_bp=("peak_spread_bp", "median"),
    maximum_peak_bp=("peak_spread_bp", "max"),
).to_string())

print("\n=== MATERIAL AND SEVERE EPISODES ===")

print(episodes.loc[
    episodes["outcome"].isin([
        "material_10bp",
        "persistent_10bp",
        "severe_15bp",
        "acute_25bp",
    ]),
    [
        "outcome",
        "event_date",
        "last_elevated_date",
        "peak_spread_bp",
        "elevated_observations",
        "transaction_calendar_adjacent_onset",
        "off_calendar_elevated_observations",
    ],
].to_string(index=False))

# =====================================================
# AT-RISK FORECAST ORIGINS
# =====================================================

# Use only distinct observations available at or
# before each weekly assessment date.

asof = pd.merge_asof(
    x[["evaluation_date"]],
    obs.assign(
        quiet_6bp=spread.lt(6).rolling(GAP).sum().eq(GAP),
        quiet_10bp=spread.lt(10).rolling(GAP).sum().eq(GAP),
    )[[
        "evaluation_date",
        "funding_anchor",
        "quiet_6bp",
        "quiet_10bp",
        "transaction_calendar_adjacent",
    ]],
    on="evaluation_date",
    direction="backward",
)

original_eligible = x[
    "eligible_early_warning_origin"
].eq(True)

assert original_eligible.sum() == 311

# Separate first-onset forecasting from forecasting
# escalation during an existing episode.

strict_eligible = (
    original_eligible & asof["quiet_10bp"].eq(True)
)

strict_6bp = (
    original_eligible & asof["quiet_6bp"].eq(True)
)

print("\n=== FORECAST SAMPLE ===")
print("Original eligible origins:", original_eligible.sum())
print("Ten calm observations below 10bp:",
      strict_eligible.sum())
print("Ten calm observations below 6bp:",
      strict_6bp.sum())

# =====================================================
# FIXED RESEARCH CANDIDATES
# =====================================================

F = x["funding_conditions_score"]
S = x["system_liquidity_score"]
B = x["system_liquidity__B_score"]
RI = x["repo_internal_only_score"]

conditions = {
    "Baseline":
        pd.Series(True, index=x.index),

    "Funding >=25":
        F >= 25,

    "System D >=50":
        S >= 50,

    "System B >=50":
        B >= 50,

    "System D elevated and rising":
        (S >= 40) & (x["system_D_change_4w"] >= 20),

    "System B elevated and rising":
        (B >= 40) & (x["system_B_change_4w"] >= 20),

    "Internal repo >=40":
        RI >= 40,

    "System D and internal repo":
        (S >= 50) & (RI >= 40),

    "System B and internal repo":
        (B >= 50) & (RI >= 40),

    "Composite D >=20":
        x["research_composite_D"] >= 20,

    "Composite B >=20":
        x["research_composite_B"] >= 20,
}

# Calendar classification of the forecast origin
# is separate from that of the subsequent episode.

calendar_origin = asof[
    "transaction_calendar_adjacent"
].eq(True)

periods = {
    "All": pd.Series(True, index=x.index),

    "2019-2022":
        d.dt.year.le(2022)
        & d.shift(-8).dt.year.le(2022),

    "2023-2026":
        d.dt.year.ge(2023),

    "Calendar origins": calendar_origin,

    "Noncalendar origins": ~calendar_origin,
}

# Exclude forecasts spanning the descriptive
# 2022/2023 split from the earlier period.

results = []
details = []

for label in definitions:

    selected = episodes.loc[
        episodes["outcome"] == label
    ]

    sample = (
        strict_6bp if label == "elevated_6bp"
        else strict_eligible
    )

    targets = {
        "all_episodes": selected,

        "noncalendar_onsets": selected.loc[
            ~selected["transaction_calendar_adjacent_onset"]
        ],
    }

    for target_name, events in targets.items():

        for period_name, period in periods.items():

            universe = sample & period

            for h in (2,4,8):

                outcomes = {}

                for i in x.index[universe]:

                    end = d.iloc[i+h]

                    matched = events.loc[
                        (events["event_date"] > d.iloc[i])
                        & (events["confirmation_date"] <= end)
                    ]

                    outcomes[i] = matched[
                        "event_date"
                    ].tolist()

                reachable = {
                    e for hits in outcomes.values()
                    for e in hits
                }

                for name, condition in conditions.items():

                    origins = x.index[
                        universe & condition
                    ]

                    hits = {
                        i: outcomes[i] for i in origins
                    }

                    positive = sum(
                        bool(v) for v in hits.values()
                    )

                    captured = sorted({
                        e for values in hits.values()
                        for e in values
                    })

                    n = len(origins)

                    results.append({
                        "outcome": label,
                        "target": target_name,
                        "period": period_name,
                        "condition": name,
                        "horizon_weeks": h,
                        "signals": n,
                        "positive_signals": positive,
                        "non_event_signals": n-positive,
                        "event_rate_pct":
                            100*positive/n if n else None,
                        "episodes_captured": len(captured),
                        "reachable_episodes": len(reachable),
                        "episode_capture_pct":
                            100*len(captured)/len(reachable)
                            if reachable else None,
                        "out_of_sample_validated": False,
                        "research_only": True,
                    })

                    for event in captured:

                        preceding = [
                            i for i, values in hits.items()
                            if event in values
                        ]

                        earliest = min(
                            d.iloc[i] for i in preceding
                        )

                        details.append({
                            "outcome": label,
                            "target": target_name,
                            "period": period_name,
                            "condition": name,
                            "horizon_weeks": h,
                            "event_date": event,
                            "earliest_signal": earliest,
                            "lead_days":
                                (event-earliest).days,
                            "positive_signal_origins":
                                len(preceding),
                        })

summary = pd.DataFrame(results)

# =====================================================
# REPORTING
# =====================================================

selected = summary.loc[
    (summary["period"] == "All")
    & (summary["target"] == "all_episodes")
    & (summary["horizon_weeks"] == 8)
]

print("\n=== EIGHT-WEEK ECONOMIC OUTCOMES ===")

print(selected.pivot(
    index="condition",
    columns="outcome",
    values="event_rate_pct",
).round(2).to_string())

print("\n=== PERSISTENT MATERIAL PRESSURE ===")

print(selected.loc[
    selected["outcome"] == "persistent_10bp",
    [
        "condition",
        "signals",
        "positive_signals",
        "non_event_signals",
        "episodes_captured",
        "reachable_episodes",
        "episode_capture_pct",
    ],
].round(2).to_string(index=False))

print("\n=== NONCALENDAR ECONOMIC OUTCOMES ===")

print(summary.loc[
    (summary["period"] == "All")
    & (summary["target"] == "noncalendar_onsets")
    & (summary["horizon_weeks"] == 8)
].pivot(
    index="condition",
    columns="outcome",
    values="event_rate_pct",
).round(2).to_string())

print("\n=== PERIOD SENSITIVITY ===")

print(summary.loc[
    (summary["outcome"] == "persistent_10bp")
    & (summary["target"] == "all_episodes")
    & (summary["horizon_weeks"] == 8)
].pivot(
    index="condition",
    columns="period",
    values="event_rate_pct",
).round(2).to_string())

event_details = pd.DataFrame(details)

print("\n=== EPISODE-SPECIFIC LEAD TIMES ===")

print(event_details.loc[
    (event_details["period"] == "All")
    & (event_details["target"] == "all_episodes")
    & (event_details["horizon_weeks"] == 8)
    & event_details["outcome"].isin([
        "persistent_10bp",
        "severe_15bp",
        "acute_25bp",
    ])
    & event_details["condition"].isin([
        "System D elevated and rising",
        "System D and internal repo",
        "Funding >=25",
    ])
].to_string(index=False))

outputs = {
    "integrated_economic_outcome_episodes.csv":
        episodes,

    "integrated_economic_outcome_validation.csv":
        summary,

    "integrated_economic_outcome_lead_times.csv":
        event_details,
}

for filename, frame in outputs.items():

    path = R / filename

    frame.to_csv(path, index=False)

    print("\nReport:", path)

    print("SHA256:", hashlib.sha256(
        path.read_bytes()
    ).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

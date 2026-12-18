"""Calendar, economic episode and early-warning sensitivity research."""

import hashlib
import pandas as pd
import numpy as np

from pathlib import Path

R = Path("reports")

PATH = R / "integrated_weekly_trajectory_research.csv"

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "f39bd9e66904282baaf966e5103914d"
    "0daa0455d3d867f535e33fae4205a0eef"
)

x = pd.read_csv(PATH)
daily = pd.read_csv(R / "funding_repo_daily_research.csv")

for frame in (x, daily):
    frame["evaluation_date"] = pd.to_datetime(
        frame["evaluation_date"]
    )

x = x.sort_values("evaluation_date").reset_index(drop=True)
daily = daily.sort_values("evaluation_date").reset_index(drop=True)

assert len(x) == 410
assert len(daily) == 1969

assert x["evaluation_date"].is_unique
assert daily["evaluation_date"].is_unique

d = x["evaluation_date"]
f = daily["funding_score"]
spread = daily["funding_spread_bp"]

assert f.notna().all()
assert spread.notna().all()

daily["funding_anchor"] = pd.to_datetime(
    daily["funding_anchor"]
)

anchor = daily["funding_anchor"]

eligible = x["eligible_early_warning_origin"].eq(True)

assert eligible.sum() == 311

print("=== DAILY DATA VALIDATION ===")
print("Daily assessments:", len(daily))
print("Eligible forecast origins:", eligible.sum())
print("Spread range, bp:", spread.min(), spread.max())

print("Repeated funding observation dates:",
      anchor.duplicated().sum())


# Calendar proximity uses the underlying transaction
# observation date, not its subsequent publication date.
# Three calendar days is an exploratory convention.

def calendar_adjacent(dates, days=3):

    end = dates + pd.offsets.MonthEnd(0)
    start = dates - pd.offsets.MonthBegin(1)

    # Explicit first calendar day of current month.
    start = dates.dt.to_period("M").dt.to_timestamp()

    return (
        ((dates-start).dt.days < days)
        | ((end-dates).dt.days < days)
    )


daily["calendar_adjacent"] = calendar_adjacent(anchor)

daily["quarter_year_end_adjacent"] = (
    daily["calendar_adjacent"]
    & (
        (
            anchor.dt.month.isin([3,6,9,12])
            & (
                anchor + pd.offsets.MonthEnd(0) - anchor
            ).dt.days.lt(3)
        )
        | (
            anchor.dt.month.isin([1,4,7,10])
            & anchor.dt.day.le(3)
        )
    )
)


# Reproduce original daily onset count.

original = (
    (f >= 50)
    & (f.shift(-1) >= 50)
    & (f.shift(1) < 50)
)

assert original.sum() == 33

print("\n=== ORIGINAL ONSET CALENDAR DISTRIBUTION ===")

print(
    daily.loc[original, "calendar_adjacent"]
    .value_counts()
)

print(daily.loc[original, [
    "evaluation_date",
    "funding_anchor",
    "funding_score",
    "funding_spread_bp",
    "calendar_adjacent",
    "quarter_year_end_adjacent",
]].to_string(index=False))


# Construct elevated runs and consolidate neighboring
# runs separated by fewer than N calm assessments.
#
# Episode onset is the first qualifying run.
# Confirmation must occur within the forecast horizon.
# Peak and end-date statistics are retrospective only.

def build_episodes(mask, minimum_run, calm_gap, label):

    mask = mask.fillna(False).to_numpy(dtype=bool)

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

        previous = clusters[-1][-1]

        gap = int(run[0]-previous[-1]-1)

        if gap < calm_gap:
            clusters[-1].append(run)
        else:
            clusters.append([run])

    records = []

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

        block = daily.iloc[i:last+1]

        peak = block.loc[
            block["funding_spread_bp"].idxmax()
        ]

        records.append({
            "outcome": label,
            "event_date": daily.loc[i, "evaluation_date"],
            "confirmation_date":
                daily.loc[confirmed, "evaluation_date"],
            "last_elevated_date":
                daily.loc[last, "evaluation_date"],
            "onset_observation_date":
                daily.loc[i, "funding_anchor"],
            "calendar_adjacent_onset":
                bool(daily.loc[i, "calendar_adjacent"]),
            "quarter_year_end_adjacent_onset":
                bool(daily.loc[i,
                    "quarter_year_end_adjacent"]),
            "peak_spread_bp":
                float(block["funding_spread_bp"].max()),
            "peak_spread_date": peak["evaluation_date"],
            "peak_funding_score":
                float(block["funding_score"].max()),
            "assessment_span": last-i+1,
            "elevated_assessments":
                int(mask[i:last+1].sum()),
            "calendar_and_noncalendar_elevation":
                bool(
                    daily.loc[i:last, "calendar_adjacent"]
                    .to_numpy()[mask[i:last+1]].any()
                    and
                    (~daily.loc[i:last, "calendar_adjacent"]
                    .to_numpy()[mask[i:last+1]]).any()
                ),
            "research_only": True,
        })

    return records


definitions = [
    ("score50_original", f >= 50, 2, 1),
    ("score50_gap5", f >= 50, 2, 5),
    ("score50_gap10", f >= 50, 2, 10),
    ("spread6bp_gap10", spread >= 6, 2, 10),
    ("spread10bp_gap10", spread >= 10, 1, 10),
    ("spread10bp_persistent_gap10", spread >= 10, 2, 10),
]

records = []

for label, mask, minimum, gap in definitions:

    records.extend(
        build_episodes(mask, minimum, gap, label)
    )

episodes = pd.DataFrame(records)

print("\n=== ALTERNATIVE EVENT DEFINITIONS ===")

print(
    episodes.groupby("outcome").agg(
        episodes=("event_date", "size"),
        calendar_onsets=("calendar_adjacent_onset", "sum"),
        median_peak_spread=("peak_spread_bp", "median"),
        maximum_spread=("peak_spread_bp", "max"),
    ).round(3).to_string()
)

print("\n=== CONSOLIDATED FUNDING EPISODES ===")

print(episodes.loc[
    episodes["outcome"] == "score50_gap10",
    [
        "event_date",
        "confirmation_date",
        "last_elevated_date",
        "onset_observation_date",
        "peak_spread_bp",
        "elevated_assessments",
        "calendar_adjacent_onset",
        "calendar_and_noncalendar_elevation",
    ],
].to_string(index=False))


# Preserve the original common sample and previously
# investigated conditions. No threshold optimization.

F = x["funding_conditions_score"]
S = x["system_liquidity_score"]
B = x["system_liquidity__B_score"]
RI = x["repo_internal_only_score"]
TI = x["treasury_intermediation_score"]
TA = x["treasury_market_activity_score"]

conditions = {
    "Baseline":
        pd.Series(True, index=x.index),

    "Funding >=25":
        F >= 25,

    "System D >=50":
        S >= 50,

    "System B >=50":
        B >= 50,

    "System D >=75":
        S >= 75,

    "System B >=75":
        B >= 75,

    "System D elevated and rising":
        (S >= 40) & (x["system_D_change_4w"] >= 20),

    "System B elevated and rising":
        (B >= 40) & (x["system_B_change_4w"] >= 20),

    "System D and internal repo":
        (S >= 50) & (RI >= 40),

    "System B and internal repo":
        (B >= 50) & (RI >= 40),

    "System D and TI":
        (S >= 50) & (TI >= 25),

    "Composite D >=20":
        x["research_composite_D"] >= 20,

    "Composite B >=20":
        x["research_composite_B"] >= 20,

    "Two factors >=50":
        x["factor_count_ge_50"] >= 2,
}


# Calendar-sensitive targets are defined from episode
# onset dates. Calendar-started episodes can persist
# beyond calendar boundaries, so retain both versions.

targets = {}

for label in episodes["outcome"].unique():

    selected = episodes.loc[episodes["outcome"] == label]

    targets[label] = selected

    targets[label + "_noncalendar"] = selected.loc[
        ~selected["calendar_adjacent_onset"]
    ]


# Also test sensitivity to forecast origins located
# near calendar boundaries.

origin_calendar = calendar_adjacent(d)

samples = {
    "All": eligible,
    "Noncalendar origins": eligible & ~origin_calendar,
    "2019-2022": eligible & (d.dt.year <= 2022),
    "2023-2026": eligible & (d.dt.year >= 2023),
}

results = []
details = []

for sample_name, sample in samples.items():

    for target_name, events in targets.items():

        for condition_name, condition in conditions.items():

            origins = x.index[sample & condition]

            for h in (2,4,8):

                hits = {}

                for i in origins:

                    start = d.iloc[i]
                    end = d.iloc[i+h]

                    matched = events.loc[
                        (events["event_date"] > start)
                        & (events["confirmation_date"] <= end)
                    ]

                    hits[i] = matched["event_date"].tolist()

                positive = sum(bool(v) for v in hits.values())

                distinct = sorted({
                    event
                    for values in hits.values()
                    for event in values
                })

                n = len(origins)

                results.append({
                    "sample": sample_name,
                    "outcome": target_name,
                    "condition": condition_name,
                    "horizon_weeks": h,
                    "assessments": n,
                    "positive_assessments": positive,
                    "no_event_assessments": n-positive,
                    "event_rate_pct":
                        100*positive/n if n else None,
                    "distinct_episodes_captured": len(distinct),
                    "target_episodes_in_full_history": len(events),
                    "research_only": True,
                    "out_of_sample_validated": False,
                })

                for event in distinct:

                    preceding = [
                        i for i, values in hits.items()
                        if event in values
                    ]

                    first = min(
                        d.iloc[i] for i in preceding
                    )

                    details.append({
                        "sample": sample_name,
                        "outcome": target_name,
                        "condition": condition_name,
                        "horizon_weeks": h,
                        "event_date": event,
                        "first_signal": first,
                        "maximum_lead_days": (event-first).days,
                        "positive_signal_origins": len(preceding),
                    })

summary = pd.DataFrame(results)

# Reproduce earlier results as a control.

control = summary.loc[
    (summary["sample"] == "All")
    & (summary["outcome"] == "score50_original")
    & (summary["condition"] == "Baseline")
    & (summary["horizon_weeks"] == 8)
]

assert len(control) == 1
assert control.iloc[0]["positive_assessments"] == 79


print("\n=== EIGHT-WEEK EPISODE SENSITIVITY ===")

selected_targets = [
    "score50_original",
    "score50_gap10",
    "score50_gap10_noncalendar",
    "spread10bp_gap10",
    "spread10bp_persistent_gap10",
]

selected = summary.loc[
    (summary["sample"] == "All")
    & (summary["horizon_weeks"] == 8)
    & summary["outcome"].isin(selected_targets)
]

print(selected.pivot(
    index="condition",
    columns="outcome",
    values="event_rate_pct",
).round(2).to_string())

print("\n=== NONCALENDAR EPISODE COUNTS ===")

print(summary.loc[
    (summary["sample"] == "All")
    & (summary["outcome"] == "score50_gap10_noncalendar")
    & (summary["horizon_weeks"] == 8),
    [
        "condition",
        "assessments",
        "positive_assessments",
        "no_event_assessments",
        "distinct_episodes_captured",
    ],
].to_string(index=False))


print("\n=== STRONGEST CANDIDATE SIGNAL DATES ===")

for label in [
    "Funding >=25",
    "System D and internal repo",
    "System D elevated and rising",
]:

    print("\n", label)

    cols = [
        "evaluation_date",
        "funding_conditions_score",
        "system_liquidity_score",
        "system_D_change_4w",
        "repo_internal_only_score",
        "treasury_intermediation_score",
        "research_composite_D",
    ]

    out = x.loc[eligible & conditions[label], cols]

    print(out.round(3).to_string(index=False))


print("\n=== SEPTEMBER 2019 FORECAST ELIGIBILITY ===")

print(x.loc[
    d.between("2019-07-26", "2019-09-20"),
    [
        "evaluation_date",
        "eligible_early_warning_origin",
        "funding_conditions_score",
        "system_liquidity_score",
        "system_D_change_4w",
        "repo_internal_only_score",
    ],
].to_string(index=False))


outputs = {
    "integrated_funding_economic_episodes.csv": episodes,
    "integrated_episode_forward_outcomes.csv": summary,
    "integrated_episode_event_details.csv": pd.DataFrame(details),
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

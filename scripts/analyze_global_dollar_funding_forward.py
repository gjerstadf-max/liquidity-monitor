"""Global Dollar Funding forward outcomes and episode research."""

import hashlib
import pandas as pd

from pathlib import Path

PATH = Path(
    "reports/global_dollar_funding_weekly_pit_research.csv"
)

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "36b11820ee3046e4784335a96a0fd19f"
    "ef55729a9bd6b0025af28018ce62d3c8"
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
assert (x["status"] == "calculated").all()

bank = pd.read_csv(
    "reports/bank_funding_weekly_pit_research.csv"
)

bank["evaluation_date"] = pd.to_datetime(
    bank["evaluation_date"]
)

x = x.merge(
    bank[[
        "evaluation_date",
        "primary_credit_ratio_pct",
        "primary_date",
    ]],
    on="evaluation_date",
    validate="one_to_one",
)

assert len(x) == 410

daily = pd.read_csv(
    "reports/funding_repo_daily_research.csv"
)

daily["evaluation_date"] = pd.to_datetime(
    daily["evaluation_date"]
)

daily = daily.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(daily) == 1969
assert set(x["evaluation_date"]) <= set(
    daily["evaluation_date"]
)

d = x["evaluation_date"]
s = x["swap_bn"]
f = x["fima_bn"]
p = x["primary_credit_ratio_pct"]

s1 = x["swap_change_1w_bn"]
s4 = x["swap_change_4w_bn"]

f1 = x["fima_change_1w_bn"]
f4 = x["fima_change_4w_bn"]

applicable = x["fima_applicable"]

new_swap = (
    x["swap_date"] != x["swap_date"].shift(1)
)

new_fima = (
    x["fima_date"] != x["fima_date"].shift(1)
) & applicable

new_primary = (
    x["primary_date"] != x["primary_date"].shift(1)
)

full_followup = d.shift(-8).notna()

# Matched samples with complete forward horizons.
# FIMA comparisons exclude the pre-operational period
# and incomplete launch-period change histories.

samples = {
    "swap_full": (
        full_followup
        & new_swap
        & s1.notna()
        & s4.notna()
    ),

    "post_fima": (
        full_followup
        & new_swap
        & new_fima
        & applicable
        & s1.notna()
        & s4.notna()
        & f1.notna()
        & f4.notna()
    ),
}

print("=== RESEARCH SAMPLE COVERAGE ===")

for label, mask in samples.items():
    print(label, int(mask.sum()))

print("Repeated swap anchors:", int((~new_swap).sum()))

print("Repeated operational FIMA anchors:", int(
    (applicable & ~new_fima).sum()
))

print("\nIncomplete operational FIMA windows:")

print(x.loc[
    applicable
    & (x["fima_window_contiguous"] == False),
    [
        "evaluation_date",
        "fima_date",
        "fima_window_observations",
        "fima_bn",
    ]
].to_string(index=False))


def threshold_events(values, threshold, fresh, valid):

    onset = (
        (values >= threshold)
        & (values.shift(1) < threshold)
        & fresh
        & valid
        & valid.shift(1, fill_value=False)
    )

    return [
        (day, day)
        for day in d[onset]
    ]


all_valid = pd.Series(True, index=x.index)

events = {
    "swap_watch": threshold_events(
        s, 10, new_swap, all_valid
    ),

    "swap_material": threshold_events(
        s, 50, new_swap, all_valid
    ),

    "fima_watch": threshold_events(
        f, 5, new_fima, applicable
    ),

    "bank_watch": threshold_events(
        p, .10, new_primary, all_valid
    ),
}

# Distinct daily overnight funding onsets.
# Require a second elevated assessment to confirm.

funding = daily["funding_score"]

onset = (
    (funding >= 50)
    & (funding.shift(-1) >= 50)
    & (funding.shift(1) < 50)
)

events["overnight_funding"] = list(zip(
    daily.loc[onset, "evaluation_date"],
    daily["evaluation_date"].shift(-1).loc[onset],
))

calm = dict(zip(
    daily["evaluation_date"],
    (funding < 50).rolling(5).sum() == 5,
))

eligibility = {
    "swap_watch": (
        (s < 10) & (s.shift(1) < 10)
    ),

    "swap_material": (
        (s < 50) & (s.shift(1) < 50)
    ),

    "fima_watch": (
        applicable
        & applicable.shift(1, fill_value=False)
        & (f < 5)
        & (f.shift(1) < 5)
    ),

    "bank_watch": (
        (p < .10) & (p.shift(1) < .10)
    ),

    "overnight_funding": (
        d.map(calm).fillna(False)
    ),
}

print("\n=== DISTINCT THRESHOLD ONSETS ===")

for outcome, dates in events.items():

    print(outcome, len(dates))

    if outcome != "overnight_funding":
        print([str(a.date()) for a, b in dates])


# Fixed exploratory thresholds.
# No optimization of cutoffs.

swap_conditions = {
    "Baseline": all_valid,

    "Swap balance >=1B below Watch":
        (s >= 1) & (s < 10),

    "Swap balance >=5B below Watch":
        (s >= 5) & (s < 10),

    "Swap increase 1w >=1B":
        s1 >= 1,

    "Swap increase 1w >=5B":
        s1 >= 5,

    "Swap increase 4w >=2B":
        s4 >= 2,

    "Swap increase 4w >=5B":
        s4 >= 5,

    "Rising swaps below Watch":
        (s < 10) & (s1 >= 1),

    "Persistent swap increases":
        (s1 > 0)
        & (s1.shift(1) > 0)
        & new_swap
        & new_swap.shift(1, fill_value=False),

    "Swap Watch or higher":
        s >= 10,

    "Global score >=50":
        x["global_dollar_score"] >= 50,

    "Bank Funding score >=50":
        x["bank_funding_score"] >= 50,

    "Global and Bank scores >=50":
        (x["global_dollar_score"] >= 50)
        & (x["bank_funding_score"] >= 50),
}

fima_conditions = {
    **swap_conditions,

    "FIMA balance >=1B below Watch":
        (f >= 1) & (f < 5),

    "FIMA increase 1w >=1B":
        f1 >= 1,

    "FIMA increase 4w >=1B":
        f4 >= 1,

    "FIMA Watch without Swap Watch":
        (f >= 5) & (s < 10),

    "FIMA Watch and Bank score >=50":
        (f >= 5)
        & (x["bank_funding_score"] >= 50),
}

results = []
details = []

for sample_name, sample in samples.items():

    conditions = (
        swap_conditions
        if sample_name == "swap_full"
        else fima_conditions
    )

    for outcome, eligible in eligibility.items():

        # Do not include pre-FIMA periods in its baseline.
        if (
            outcome == "fima_watch"
            and sample_name != "post_fima"
        ):
            continue

        universe = sample & eligible

        for name, condition in conditions.items():

            origins = x.index[universe & condition]

            for h in (2, 4, 8):

                hits = {}

                for i in origins:

                    start = d.iloc[i]
                    end = d.iloc[i+h]

                    hits[i] = [
                        event_date
                        for event_date, confirmed in events[outcome]
                        if start < event_date
                        and confirmed <= end
                    ]

                positive = sum(
                    bool(v) for v in hits.values()
                )

                distinct = sorted({
                    event_date
                    for dates in hits.values()
                    for event_date in dates
                })

                results.append({
                    "sample": sample_name,
                    "outcome": outcome,
                    "condition": name,
                    "horizon_weeks": h,
                    "assessments": len(origins),
                    "positive_assessments": positive,
                    "event_rate_pct": (
                        100 * positive / len(origins)
                        if len(origins) else None
                    ),
                    "distinct_event_dates": len(distinct),
                    "research_only": True,
                    "out_of_sample_validated": False,
                })

                for event_date in distinct:

                    preceding = [
                        i for i, dates in hits.items()
                        if event_date in dates
                    ]

                    earliest = min(
                        d.iloc[i] for i in preceding
                    )

                    details.append({
                        "sample": sample_name,
                        "outcome": outcome,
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

for sample_name in samples:

    for outcome in eligibility:

        sub = summary.loc[
            (summary["sample"] == sample_name)
            & (summary["outcome"] == outcome)
        ]

        if sub.empty:
            continue

        print(f"\n=== {sample_name}: {outcome} ===")

        print(sub.pivot(
            index=["condition", "assessments"],
            columns="horizon_weeks",
            values="event_rate_pct",
        ).round(2).to_string())

        print("\nEight-week distinct events:")

        print(sub.loc[
            sub["horizon_weeks"] == 8,
            [
                "condition",
                "positive_assessments",
                "distinct_event_dates",
            ]
        ].to_string(index=False))


# Contiguous elevated weekly episodes.
# These are clusters of assessments, not necessarily
# independent economic crises.

episodes = []

for label, elevated in {
    "swap_watch": s >= 10,
    "swap_material": s >= 50,
    "fima_watch": applicable & (f >= 5),
    "global_score_50": x["global_dollar_score"] >= 50,
}.items():

    groups = elevated.ne(
        elevated.shift()
    ).cumsum()

    for _, episode in x.loc[elevated].groupby(
        groups[elevated]
    ):

        start = episode.iloc[0]
        last = episode.iloc[-1]

        peak = episode.loc[
            episode["global_dollar_score"].idxmax()
        ]

        next_index = episode.index[-1] + 1

        next_normal = (
            str(d.iloc[next_index].date())
            if next_index < len(x)
            else None
        )

        episodes.append({
            "episode_type": label,
            "start": str(start["evaluation_date"].date()),
            "last_elevated":
                str(last["evaluation_date"].date()),
            "next_below_threshold": next_normal,
            "weekly_assessments": len(episode),
            "distinct_swap_dates":
                episode["swap_date"].nunique(),
            "distinct_fima_dates":
                episode["fima_date"].nunique(),
            "peak_global_score":
                peak["global_dollar_score"],
            "peak_swap_bn": episode["swap_bn"].max(),
            "peak_fima_bn": episode["fima_bn"].max(),
            "initial_funding_score":
                start["funding_score"],
            "initial_bank_score":
                start["bank_funding_score"],
            "peak_funding_score":
                episode["funding_score"].max(),
            "peak_bank_score":
                episode["bank_funding_score"].max(),
            "research_only": True,
        })

episode_table = pd.DataFrame(episodes)

print("\n=== ELEVATED UTILIZATION EPISODES ===")

print(episode_table.round(3).to_string(index=False))

outputs = {
    "reports/global_dollar_funding_forward_outcomes.csv":
        summary,

    "reports/global_dollar_funding_forward_event_details.csv":
        pd.DataFrame(details),

    "reports/global_dollar_funding_episodes.csv":
        episode_table,
}

for filename, frame in outputs.items():

    path = Path(filename)

    frame.to_csv(path, index=False)

    print("\nReport:", path)

    print("SHA256:", hashlib.sha256(
        path.read_bytes()
    ).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

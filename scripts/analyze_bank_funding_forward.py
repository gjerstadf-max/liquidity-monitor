"""Weekly Bank Funding vulnerability research.

Actual prior-day ALFRED vintages for bank indicators.
Nominal publication-adjusted overnight funding outcomes.
Exploratory research, not an out-of-sample forecast.
"""

import hashlib
import pandas as pd

from pathlib import Path

PATH = Path(
    "reports/bank_funding_weekly_pit_research.csv"
)

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "fcd3b220ca2c26f78157d743e7a2b2712"
    "10febb9f372d9813323bac302d4db61"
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

# Confirm weekly source dates against daily research.

assert set(x["evaluation_date"]) <= set(
    daily["evaluation_date"]
)

p = x["primary_credit_ratio_pct"]
credit = x["primary_credit_bn"]
small = x["small_4w_pct"]
relative = x["relative_4w_pp"]
time_share = x[
    "small_time_deposit_share_change_4w_pp"
]

# Changes in published four-week deposit growth.
# Do not treat a repeated deposit anchor as new data.

new_deposit = (
    x["deposit_date"] != x["deposit_date"].shift(1)
)

x["small_4w_acceleration_pp"] = (
    small - small.shift(1)
).where(new_deposit)

x["primary_credit_change_4w_bn"] = (
    credit - credit.shift(4)
)

# Require distinct weekly deposit anchors
# for consecutive deterioration.

x["persistent_small_decline"] = (
    (small <= -.5)
    & (small.shift(1) <= -.5)
    & new_deposit
)

print("=== DATA COVERAGE ===")

print("Weekly assessments:", len(x))

print("Repeated deposit anchors:", (
    ~new_deposit
).sum())

print("Missing time-share changes:",
      time_share.isna().sum())

print("Missing acceleration measures:",
      x["small_4w_acceleration_pp"].isna().sum())


# Define distinct primary-credit threshold onsets.

bank_onsets = {}

for threshold in (.10, .25):

    above = p >= threshold

    onset = (
        above
        & (p.shift(1) < threshold)
        & (
            x["primary_date"]
            != x["primary_date"].shift(1)
        )
    )

    bank_onsets[threshold] = x.loc[
        onset,
        "evaluation_date",
    ].tolist()

    print(
        f"\nPrimary credit onsets >= {threshold}%:"
    )

    print(x.loc[onset, [
        "evaluation_date",
        "primary_credit_bn",
        "primary_credit_ratio_pct",
        "small_4w_pct",
        "relative_4w_pp",
    ]].to_string(index=False))


# Identify distinct daily funding episodes.
# An event requires at least two consecutive
# daily assessment scores >= 50.

f = daily["funding_score"]

funding_onset = (
    (f >= 50)
    & (f.shift(-1) >= 50)
    & (f.shift(1) < 50)
)

funding_events = daily.loc[
    funding_onset,
    ["evaluation_date"],
].copy()

funding_events["confirmation_date"] = (
    daily["evaluation_date"]
    .shift(-1)
    .loc[funding_onset]
)

funding_index = daily.set_index(
    "evaluation_date"
)

funding_calm = (
    (f < 50).rolling(5).sum() == 5
)

calm_by_date = dict(zip(
    daily["evaluation_date"],
    funding_calm,
))

# Four outcome definitions.
# Bank threshold tests require two preceding
# assessment readings including the current
# reading to remain below the threshold.

eligibility = {
    "bank_watch": (
        (p < .10)
        & (p.shift(1) < .10)
    ),

    "bank_material": (
        (p < .25)
        & (p.shift(1) < .25)
    ),

    "bank_acceleration": (
        (p < .10)
        & (p.shift(1) < .10)
    ),

    "overnight_funding": (
        x["evaluation_date"]
        .map(calm_by_date)
        .fillna(False)
    ),
}

horizons = (2, 4, 8)

# Store distinct event dates for each forecast origin.

hits = {}

for i, row in x.iterrows():

    start = row["evaluation_date"]

    for h in horizons:

        if i + h >= len(x):
            continue

        end = x.loc[i+h, "evaluation_date"]

        future = x.iloc[i+1:i+h+1]

        for outcome, dates in [
            ("bank_watch", bank_onsets[.10]),
            ("bank_material", bank_onsets[.25]),
        ]:

            hits[(i, h, outcome)] = [
                d for d in dates
                if start < d <= end
            ]

        # Acceleration measured against borrowing
        # at the forecast origin.

        increases = future.loc[
            (
                future["primary_credit_bn"]
                >= row["primary_credit_bn"] + 10
            )
            & (
                future["primary_credit_bn"]
                >= 1.5 * row["primary_credit_bn"]
            )
            & (
                future["primary_date"]
                != row["primary_date"]
            )
        ]

        hits[(i, h, "bank_acceleration")] = (
            increases["evaluation_date"].tolist()
        )

        events = funding_events.loc[
            (
                funding_events["evaluation_date"]
                > start
            )
            & (
                funding_events["confirmation_date"]
                <= end
            )
        ]

        hits[(i, h, "overnight_funding")] = (
            events["evaluation_date"].tolist()
        )


# Exploratory thresholds.
# No thresholds are calibrated or optimized here.

conditions = {
    "Baseline":
        pd.Series(True, index=x.index),

    "Small deposits down >=0.5%":
        small <= -.5,

    "Small deposits down >=1%":
        small <= -1,

    "Small deposits down >=2%":
        small <= -2,

    "Relative deterioration >=1pp":
        relative <= -1,

    "Relative deterioration >=1.5pp":
        relative <= -1.5,

    "Persistent small deposit decline":
        x["persistent_small_decline"],

    "Deposit growth deceleration >=0.5pp":
        x["small_4w_acceleration_pp"] <= -.5,

    "Small deposits down >=1% over 13w":
        x["small_13w_pct"] <= -1,

    "Time deposit share up >=0.5pp":
        time_share >= .5,

    "Small deposits down + time share rising":
        (small <= -.5)
        & (time_share >= .5),

    "Small deposits down + relative weakness":
        (small <= -.5)
        & (relative <= -1),

    "Existing severe deposit flight":
        (small <= -2)
        & (relative <= -1.5),

    "Deposit-only score >=5":
        x["deposit_only_score"] >= 5,

    "Deposit-only score >=10":
        x["deposit_only_score"] >= 10,

    "Primary credit >=0.05% but below Watch":
        (p >= .05) & (p < .10),
}

# Use matched complete-case samples.
# Exclude repeated anchors when testing acceleration
# and persistence.

complete = (
    x["small_4w_acceleration_pp"].notna()
    & time_share.notna()
    & x["small_13w_pct"].notna()
)

# Consistent 8-assessment follow-up
# across all forecast horizons.

complete &= (
    x["evaluation_date"].shift(-8).notna()
)

results = []
event_details = []

for outcome, eligible in eligibility.items():

    universe = eligible & complete

    for name, mask in conditions.items():

        indices = x.index[universe & mask]

        for h in horizons:

            events = {
                i: hits[(i, h, outcome)]
                for i in indices
            }

            positive = sum(
                bool(v) for v in events.values()
            )

            distinct = sorted({
                d
                for dates in events.values()
                for d in dates
            })

            results.append({
                "outcome": outcome,
                "condition": name,
                "horizon_weeks": h,
                "assessments": len(indices),
                "positive_assessments": positive,
                "event_rate_pct": (
                    100 * positive / len(indices)
                    if len(indices) else None
                ),
                "distinct_event_dates": len(distinct),
            })

            for event_date in distinct:

                origins = [
                    i for i, dates in events.items()
                    if event_date in dates
                ]

                earliest = min(
                    x.loc[i, "evaluation_date"]
                    for i in origins
                )

                event_details.append({
                    "outcome": outcome,
                    "condition": name,
                    "horizon_weeks": h,
                    "event_date": str(
                        event_date.date()
                    ),
                    "earliest_signal_date": str(
                        earliest.date()
                    ),
                    "maximum_lead_calendar_days": (
                        event_date-earliest
                    ).days,
                    "preceding_signal_assessments":
                        len(origins),
                })


summary = pd.DataFrame(results)

for outcome in eligibility:

    print(f"\n=== OUTCOME: {outcome} ===")

    table = summary.loc[
        summary["outcome"] == outcome
    ]

    print(table.pivot(
        index=["condition", "assessments"],
        columns="horizon_weeks",
        values="event_rate_pct",
    ).round(2).to_string())

    print("\nDistinct event dates, 8-week horizon:")

    print(table.loc[
        table["horizon_weeks"] == 8,
        [
            "condition",
            "positive_assessments",
            "distinct_event_dates",
        ]
    ].to_string(index=False))


print("\n=== MONTHLY RESEARCH SCHEDULE CHECK ===")

monthly = pd.read_csv(
    "reports/bank_funding_vintage_audit.csv"
)

missing = set(
    pd.to_datetime(monthly["evaluation_date"])
) - set(x["evaluation_date"])

print("Monthly dates outside weekly schedule:",
      sorted(missing))


print("\n=== PRE-CRISIS INDICATORS ===")

columns = [
    "evaluation_date",
    "primary_credit_ratio_pct",
    "small_4w_pct",
    "small_13w_pct",
    "relative_4w_pp",
    "small_4w_acceleration_pp",
    "small_time_deposit_share_pct",
    "small_time_deposit_share_change_4w_pp",
    "bank_funding_score",
]

for start, end in [
    ("2020-01-01", "2020-03-31"),
    ("2022-09-01", "2023-03-31"),
]:

    print("\nPeriod:", start, end)

    print(x.loc[
        x["evaluation_date"].between(start, end),
        columns,
    ].round(4).to_string(index=False))


summary["research_only"] = True
summary["out_of_sample_validated"] = False

summary.to_csv(
    "reports/bank_funding_forward_outcomes.csv",
    index=False,
)

pd.DataFrame(event_details).to_csv(
    "reports/bank_funding_forward_event_details.csv",
    index=False,
)

x.to_csv(
    "reports/bank_funding_vulnerability_research.csv",
    index=False,
)

for path in [
    "reports/bank_funding_forward_outcomes.csv",
    "reports/bank_funding_forward_event_details.csv",
    "reports/bank_funding_vulnerability_research.csv",
]:

    print("\nReport:", path)

    print("SHA256:", hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

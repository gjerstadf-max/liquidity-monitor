"""Exploratory cross-factor and forward-outcome research."""

import pandas as pd

activity = pd.read_csv(
    "reports/treasury_market_activity_daily_research.csv"
)

funding = pd.read_csv(
    "reports/funding_repo_daily_research.csv"
)

intermediation = pd.read_csv(
    "reports/treasury_intermediation_calendar_sensitivity.csv"
)

intermediation = intermediation.loc[
    intermediation["frequency"] == "daily"
].copy()

x = activity.merge(
    funding,
    on="evaluation_date",
    validate="one_to_one",
).merge(
    intermediation[[
        "evaluation_date",
        "nominal_official_score",
        "delayed_official_score",
    ]],
    on="evaluation_date",
    validate="one_to_one",
)

x = x.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(x) == 1969
assert x["funding_score"].notna().all()

x = x.rename(columns={
    "nominal_official_score": "intermediation_score",
    "delayed_official_score": "intermediation_delayed_score",
})

print("=== CONTEMPORANEOUS CORRELATIONS ===")

columns = [
    "C_score",
    "C_supply_z",
    "C_absorption_z",
    "funding_score",
    "repo_score",
    "intermediation_score",
    "announced_gross_next_5_calendar_days",
    "announced_gross_next_10_calendar_days",
]

print("\nPearson:")
print(x[columns].corr().round(3).to_string())

print("\nSpearman:")
print(x[columns].corr(
    method="spearman"
).round(3).to_string())


# Establish an expanding historical information set.
# Upcoming issuance thresholds use prior observations only.

for h in (5, 10):

    col = f"announced_gross_next_{h}_calendar_days"

    x[f"upcoming_{h}_p90"] = (
        x[col]
        .shift(1)
        .rolling(252, min_periods=252)
        .quantile(0.90)
    )


f = x["funding_score"]

# Funding must be below 50 for five consecutive
# assessments, including the assessment date.

x["prior_funding_orderly"] = (
    (f < 50).rolling(5).sum() == 5
)

# Use the same complete outcome sample for all horizons.

eligible = (
    x["prior_funding_orderly"]
    & f.shift(-20).notna()
)

for h in (5, 10, 20):

    pairs = [
        (f.shift(-i) >= 50)
        & (f.shift(-(i + 1)) >= 50)
        for i in range(1, h)
    ]

    x[f"event_{h}"] = pd.concat(
        pairs, axis=1
    ).any(axis=1)


high_activity = x["C_score"] >= 50
high_intermediation = x["intermediation_score"] >= 50
high_intermediation_delayed = (
    x["intermediation_delayed_score"] >= 50
)

conditions = {
    "All eligible assessments":
        pd.Series(True, index=x.index),

    "Activity Normal":
        x["C_severity"] == "Normal",

    "Activity score >=50":
        high_activity,

    "Absorption z >=1.5":
        x["C_absorption_z"] >= 1.5,

    "High supply, healthy absorption":
        (x["C_supply_z"] >= 1.5)
        & (x["C_absorption_z"] < 1),

    "High supply, weak absorption":
        (x["C_supply_z"] >= 1.5)
        & (x["C_absorption_z"] >= 1),

    "Intermediation >=50":
        high_intermediation,

    "Both factors >=50":
        high_activity & high_intermediation,

    "Both >=50, holiday-delay scenario":
        high_activity & high_intermediation_delayed,
}

summary = []


def summarize(name, mask, universe):

    selected = x.loc[mask & universe]

    row = {
        "condition": name,
        "assessments": len(selected),
    }

    for h in (5, 10, 20):

        events = int(selected[f"event_{h}"].sum())

        row[f"events_{h}"] = events

        row[f"event_rate_{h}_pct"] = (
            100 * events / len(selected)
            if len(selected) else None
        )

    return row


for name, mask in conditions.items():

    summary.append(
        summarize(name, mask, eligible)
    )


print("\n=== FORWARD FUNDING OUTCOMES ===")

print(pd.DataFrame(summary).round(2).to_string(
    index=False
))


print("\n=== UPCOMING ISSUANCE RESEARCH ===")

# Compare with a baseline restricted to the same
# available threshold history.

issuance_summary = []

for h in (5, 10):

    col = f"announced_gross_next_{h}_calendar_days"
    threshold = x[f"upcoming_{h}_p90"]

    available = eligible & threshold.notna()

    high = x[col] >= threshold

    issuance_summary.extend([
        summarize(
            f"{h}d matched baseline",
            pd.Series(True, index=x.index),
            available,
        ),
        summarize(
            f"{h}d issuance >= prior p90",
            high,
            available,
        ),
        summarize(
            f"{h}d high issuance + high activity",
            high & high_activity,
            available,
        ),
        summarize(
            f"{h}d high issuance + intermediation",
            high & high_intermediation,
            available,
        ),
    ])

print(pd.DataFrame(
    issuance_summary
).round(2).to_string(index=False))


# Identify consecutive elevated activity episodes.
# Consecutive means consecutive daily assessments.

starts = high_activity & ~high_activity.shift(
    1, fill_value=False
)

x["activity_episode"] = (
    starts.cumsum().where(high_activity)
)

episodes = []

for _, group in x.loc[
    high_activity
].groupby("activity_episode"):

    first = group.iloc[0]
    last = group.iloc[-1]

    complete = (
        first.name + 20 < len(x)
    )

    episodes.append({
        "start": first["evaluation_date"],
        "end": last["evaluation_date"],
        "duration_assessments": len(group),
        "initial_activity_score": first["C_score"],
        "peak_activity_score": group["C_score"].max(),
        "initial_funding_score": first["funding_score"],
        "initial_intermediation":
            first["intermediation_score"],
        "initial_intermediation_delayed":
            first["intermediation_delayed_score"],
        "prior_funding_orderly":
            first["prior_funding_orderly"],
        "event_next_5": (
            first["event_5"] if complete else None
        ),
        "event_next_10": (
            first["event_10"] if complete else None
        ),
        "event_next_20": (
            first["event_20"] if complete else None
        ),
        "complete_forward_window": complete,
    })

episodes = pd.DataFrame(episodes)

print("\n=== ELEVATED ACTIVITY EPISODES ===")

print(episodes.round(2).to_string(index=False))

print("\nTotal episodes:", len(episodes))

print("\n=== ELIGIBLE EPISODE ONSETS ===")

onsets = episodes.loc[
    episodes["prior_funding_orderly"]
    & episodes["complete_forward_window"]
]

print("Episodes:", len(onsets))

for h in (5, 10, 20):

    print(
        f"Events within {h} assessments:",
        onsets[f"event_next_{h}"].sum(),
    )


x["research_only"] = True
x["auction_vintage_verified"] = False
x["announcement_vintage_verified"] = False

x.to_csv(
    "reports/treasury_activity_cross_factor_research.csv",
    index=False,
)

episodes.to_csv(
    "reports/treasury_activity_episodes.csv",
    index=False,
)

pd.DataFrame(
    summary + issuance_summary
).to_csv(
    "reports/treasury_activity_forward_outcomes.csv",
    index=False,
)

print("\nDatabase writes: NONE")
print("Production changes: NONE")

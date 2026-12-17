"""Exploratory CP forward-outcome and freshness research."""

import pandas as pd

cp = pd.read_csv(
    "reports/commercial_paper_daily_research.csv"
)

funding = pd.read_csv(
    "reports/funding_repo_daily_research.csv"
)

x = cp.merge(
    funding,
    on="evaluation_date",
    validate="one_to_one",
).sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(x) == 1969

print("=== CORRELATIONS ===")

columns = [
    "B_score",
    "B_spread_bp",
    "B_zscore",
    "B_spread_change_5obs_bp",
    "aa_missing_last_20",
    "B_additional_lag_business_days",
    "funding_score",
    "repo_score",
]

print("\nPearson:")
print(x[columns].corr().round(3).to_string())

print("\nSpearman:")
print(x[columns].corr(
    method="spearman"
).round(3).to_string())

f = x["funding_score"]

eligible = (
    ((f < 50).rolling(5).sum() == 5)
    & f.shift(-20).notna()
)

for h in (5, 10, 20):

    x[f"event_{h}"] = pd.concat([
        (f.shift(-i) >= 50)
        & (f.shift(-(i + 1)) >= 50)
        for i in range(1, h)
    ], axis=1).any(axis=1)

lag = x["B_additional_lag_business_days"]
spread = x["B_spread_bp"]

normal = x["B_severity"] == "Normal"
watch = x["B_severity"] == "Watch"

fresh = lag == 0
usable = lag <= 2

conditions = {
    "All eligible": pd.Series(True, index=x.index),
    "Usable baseline": usable,
    "Fresh Normal": fresh & normal,
    "Usable Normal": usable & normal,
    "Stale Normal": (lag > 2) & normal,
    "Additional lag >=1": lag >= 1,
    "Additional lag >2": lag > 2,
    "Usable Watch": usable & watch,
    "Statistical Watch below 75bp":
        usable & watch & (spread < 75),
    "Spread >=75bp": usable & (spread >= 75),
    "Spread >=100bp": usable & (spread >= 100),
    "Spread below 50bp, widening >=10bp":
        usable & (spread < 50)
        & (x["B_spread_change_5obs_bp"] >= 10),
    "Spread widening >=20bp":
        usable & (x["B_spread_change_5obs_bp"] >= 20),
    "AA missing >=5 of last 20 expected dates":
        x["aa_missing_last_20"] >= 5,
}

summary = []

for name, mask in conditions.items():

    sample = x.loc[eligible & mask]

    row = {
        "condition": name,
        "assessments": len(sample),
    }

    for h in (5, 10, 20):

        events = int(sample[f"event_{h}"].sum())

        row[f"events_{h}"] = events

        row[f"rate_{h}_pct"] = (
            100 * events / len(sample)
            if len(sample) else None
        )

    summary.append(row)

print("\n=== FORWARD FUNDING OUTCOMES ===")

print(pd.DataFrame(summary).round(2).to_string(
    index=False
))

print("\n=== ANNUAL DISTRIBUTION ===")

x["year"] = pd.to_datetime(
    x["evaluation_date"]
).dt.year

x["elevated_cp"] = x["B_score"] >= 50
x["non_normal_cp"] = ~normal
x["stale_cp"] = lag > 2

print(x.groupby("year")[[
    "elevated_cp",
    "non_normal_cp",
    "stale_cp",
]].sum().to_string())

print("\n=== ELEVATED CP EPISODES ===")

elevated = (x["B_score"] >= 50) & usable

starts = elevated & ~elevated.shift(
    1, fill_value=False
)

episode_ids = starts.cumsum().where(elevated)

episodes = []

for _, group in x.loc[elevated].groupby(
    episode_ids[elevated]
):

    first = group.iloc[0]

    row = {
        "start": first["evaluation_date"],
        "end": group.iloc[-1]["evaluation_date"],
        "assessments": len(group),
        "distinct_cp_observations":
            group["B_anchor"].nunique(),
        "peak_cp_score": group["B_score"].max(),
        "initial_funding": first["funding_score"],
        "eligible_onset": bool(eligible.loc[first.name]),
    }

    for h in (5, 10, 20):

        row[f"event_{h}"] = (
            bool(first[f"event_{h}"])
            if first.name + 20 < len(x)
            else None
        )

    episodes.append(row)

print(pd.DataFrame(episodes).round(2).to_string(
    index=False
))

pd.DataFrame(summary).to_csv(
    "reports/commercial_paper_forward_outcomes.csv",
    index=False,
)

pd.DataFrame(episodes).to_csv(
    "reports/commercial_paper_episodes.csv",
    index=False,
)

x.to_csv(
    "reports/commercial_paper_cross_factor_research.csv",
    index=False,
)

print("\nDatabase writes: NONE")
print("Production changes: NONE")

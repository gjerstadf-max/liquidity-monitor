"""Exploratory CP outstanding-volume research.

Latest revised observations, not verified historical vintages.
No database writes or production changes.
"""

import json
import hashlib
import pandas as pd

from pathlib import Path

EVIDENCE = Path(
    "data/commercial_paper_evidence_20261217T181313Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "557d0990e7347f7799838c3631e8d8a4c9"
    "80b985660a4d8805f225403bdb2c55"
)

evidence = json.loads(EVIDENCE.read_bytes())

print("=== LATEST SOURCE AUDIT SUMMARY ===")

audit = pd.read_csv(
    "reports/commercial_paper_source_audit.csv"
)

print(pd.crosstab(
    audit["symbol"],
    audit["status"],
).to_string())

x = pd.read_csv(
    "reports/commercial_paper_cross_factor_research.csv"
)

x["evaluation_date"] = pd.to_datetime(
    x["evaluation_date"]
)

x = x.sort_values(
    "evaluation_date"
).reset_index(drop=True)

assert len(x) == 1969

SERIES = {
    "financial": "cp_financial_outstanding",
    "nonfinancial": "cp_nonfinancial_outstanding",
}

f = x["funding_score"]

eligible = (
    ((f < 50).rolling(5).sum() == 5)
    & f.shift(-20).notna()
)

usable = x["B_additional_lag_business_days"] <= 2

print("\n=== OUTSTANDING SERIES ===")

for label, symbol in SERIES.items():

    item = evidence["latest"][symbol]

    metadata = item["metadata"]["seriess"][0]

    print(
        label,
        metadata["units"],
        metadata["frequency"],
        metadata["seasonal_adjustment"],
    )

    assert metadata["units"] == "Billions of Dollars"

    series = pd.DataFrame(
        item["payload"]["observations"]
    )[["date", "value"]]

    series["date"] = pd.to_datetime(series["date"])

    series["value"] = pd.to_numeric(
        series["value"],
        errors="coerce",
    )

    series = series.dropna().sort_values("date")

    assert series["date"].is_unique

    values = series.set_index("date")["value"]

    for weeks in (4, 13):

        prior_dates = (
            series["date"]
            - pd.Timedelta(weeks=weeks)
        )

        prior = values.reindex(
            prior_dates
        ).to_numpy()

        series[f"change_{weeks}w_pct"] = (
            100 * (series["value"] / prior - 1)
        )

    for delay in (7, 14):

        data = series.copy()

        data["available_date"] = (
            data["date"]
            + pd.Timedelta(days=delay)
        )

        prefix = f"{label}_{delay}d"

        data = data.rename(columns={
            "date": f"{prefix}_anchor",
            "value": f"{prefix}_outstanding_bn",
            "change_4w_pct": f"{prefix}_change_4w_pct",
            "change_13w_pct": f"{prefix}_change_13w_pct",
        })

        x = pd.merge_asof(
            x,
            data.sort_values("available_date"),
            left_on="evaluation_date",
            right_on="available_date",
            direction="backward",
            tolerance=pd.Timedelta(days=7),
        ).drop(columns=["available_date"])


def summarize(name, mask, universe, delay):

    selected = x.loc[mask & universe]

    result = {
        "publication_delay_scenario": delay,
        "condition": name,
        "assessments": len(selected),
    }

    for h in (5, 10, 20):

        events = int(selected[f"event_{h}"].sum())

        result[f"events_{h}"] = events

        result[f"rate_{h}_pct"] = (
            100 * events / len(selected)
            if len(selected) else None
        )

    return result


results = []

for delay in (7, 14):

    fin4 = x[f"financial_{delay}d_change_4w_pct"]
    nonfin4 = x[f"nonfinancial_{delay}d_change_4w_pct"]

    fin13 = x[f"financial_{delay}d_change_13w_pct"]
    nonfin13 = x[f"nonfinancial_{delay}d_change_13w_pct"]

    available = (
        eligible
        & usable
        & fin4.notna()
        & nonfin4.notna()
        & fin13.notna()
        & nonfin13.notna()
    )

    widening = x["B_spread_change_5obs_bp"] >= 10
    elevated = x["B_spread_bp"] >= 50

    conditions = {
        "Matched baseline":
            pd.Series(True, index=x.index),

        "Financial CP down >=5% over 4w":
            fin4 <= -5,

        "Nonfinancial CP down >=5% over 4w":
            nonfin4 <= -5,

        "Both down >=5% over 4w":
            (fin4 <= -5) & (nonfin4 <= -5),

        "Financial CP down >=10% over 13w":
            fin13 <= -10,

        "Nonfinancial CP down >=10% over 13w":
            nonfin13 <= -10,

        "Widening premium":
            widening,

        "Widening + nonfinancial contraction":
            widening & (nonfin4 <= -5),

        "Elevated + nonfinancial contraction":
            elevated & (nonfin4 <= -5),

        "Widening + contraction in both":
            widening
            & (nonfin4 <= -5)
            & (fin4 <= -5),
    }

    for name, mask in conditions.items():

        results.append(
            summarize(name, mask, available, delay)
        )

    print(f"\n=== CORRELATIONS: {delay}-DAY DELAY ===")

    columns = [
        f"financial_{delay}d_change_4w_pct",
        f"nonfinancial_{delay}d_change_4w_pct",
        f"financial_{delay}d_change_13w_pct",
        f"nonfinancial_{delay}d_change_13w_pct",
        "B_score",
        "funding_score",
        "repo_score",
    ]

    print(x[columns].corr().round(3).to_string())

    print("\n=== CONTRACTION BY YEAR ===")

    annual = pd.DataFrame({
        "year": x["evaluation_date"].dt.year,
        "financial_contraction": fin4 <= -5,
        "nonfinancial_contraction": nonfin4 <= -5,
        "joint_contraction":
            (fin4 <= -5) & (nonfin4 <= -5),
    })

    print(annual.groupby("year").sum().to_string())


summary = pd.DataFrame(results)

print("\n=== FORWARD FUNDING OUTCOMES ===")

print(summary.round(2).to_string(index=False))

print("\n=== MARCH-MAY 2020 ===")

period = x.loc[
    x["evaluation_date"].between(
        "2020-03-01", "2020-05-31"
    )
]

columns = [
    "evaluation_date",
    "B_score",
    "funding_score",
    "financial_7d_change_4w_pct",
    "nonfinancial_7d_change_4w_pct",
]

print(period[columns].iloc[::5].round(2).to_string(
    index=False
))

x["outstanding_vintage_verified"] = False
x["outstanding_publication_verified"] = False
x["research_only"] = True

x.to_csv(
    "reports/commercial_paper_outstanding_research.csv",
    index=False,
)

summary.to_csv(
    "reports/commercial_paper_outstanding_outcomes.csv",
    index=False,
)

for path in [
    "reports/commercial_paper_outstanding_research.csv",
    "reports/commercial_paper_outstanding_outcomes.csv",
]:

    print("\nReport:", path)

    print("SHA256:", hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest())

print("\nDatabase writes: NONE")
print("Production changes: NONE")

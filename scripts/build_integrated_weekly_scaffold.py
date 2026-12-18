"""Integrated liquidity research panel — initial scaffold.

Research only.
No production scoring, database writes or API requests.
"""

import json
import hashlib
import numpy as np
import pandas as pd

from pathlib import Path

REPORTS = Path("reports")

WEIGHTS = {
    "funding_conditions": .20,
    "system_liquidity": .15,
    "repo_market_pressure": .15,
    "treasury_intermediation": .15,
    "treasury_market_activity": .10,
    "commercial_paper": .08,
    "bank_funding": .10,
    "global_dollar_funding": .07,
}

assert abs(sum(WEIGHTS.values()) - 1) < 1e-9

inventory = {}


def read_report(filename):

    path = REPORTS / filename

    x = pd.read_csv(path)

    assert "evaluation_date" in x.columns

    x["evaluation_date"] = pd.to_datetime(
        x["evaluation_date"],
        errors="raise",
    ).dt.strftime("%Y-%m-%d")

    assert x["evaluation_date"].is_unique, (
        f"Duplicate assessment dates: {filename}"
    )

    inventory[filename] = {
        "rows": len(x),
        "first": x["evaluation_date"].min(),
        "last": x["evaluation_date"].max(),
        "sha256": hashlib.sha256(
            path.read_bytes()
        ).hexdigest(),
    }

    return x.sort_values(
        "evaluation_date"
    ).reset_index(drop=True)


print("=== INTEGRATED RESEARCH SCHEDULE ===")

daily = read_report(
    "funding_repo_daily_research.csv"
)

assert len(daily) == 1969

iso = pd.to_datetime(
    daily["evaluation_date"]
).dt.isocalendar()

daily["iso_year"] = iso.year
daily["iso_week"] = iso.week

weekly = daily.groupby(
    ["iso_year", "iso_week"],
    sort=True,
).tail(1).copy()

assert len(weekly) == 410

panel = weekly[[
    "evaluation_date",
    "funding_score",
    "repo_score",
    "funding_anchor",
    "repo_anchor",
]].copy()

panel = panel.rename(columns={
    "funding_score": "funding_conditions_score",
    "repo_score": "repo_market_pressure_score",
})

panel = panel.reset_index(drop=True)

print("Assessments:", len(panel))
print("First:", panel["evaluation_date"].min())
print("Last:", panel["evaluation_date"].max())

quality = {
    "funding_conditions":
        "Nominal publication-adjusted daily reconstruction",
    "repo_market_pressure":
        "Nominal publication-adjusted daily reconstruction",
}

print("\n=== BANK AND GLOBAL DOLLAR FUNDING ===")

bank = read_report(
    "bank_funding_weekly_pit_research.csv"
)

global_dollar = read_report(
    "global_dollar_funding_weekly_pit_research.csv"
)

for label, frame in [
    ("Bank Funding", bank),
    ("Global Dollar Funding", global_dollar),
]:

    assert len(frame) == 410

    assert (
        frame["evaluation_date"]
        == panel["evaluation_date"]
    ).all()

    assert (frame["status"] == "calculated").all()

    for source, target in [
        ("funding_score", "funding_conditions_score"),
        ("repo_score", "repo_market_pressure_score"),
    ]:

        assert np.allclose(
            frame[source],
            panel[target],
            rtol=0,
            atol=1e-8,
            equal_nan=True,
        ), f"{label}: inconsistent {source}"

    print(label, "schedule and embedded scores verified")

assert np.allclose(
    bank["bank_funding_score"],
    global_dollar["bank_funding_score"],
    rtol=0,
    atol=1e-8,
)

print("Bank Funding cross-report reconciliation: PASS")


def attach(frame, factor, score_column):

    global panel

    assert score_column in frame.columns

    selected = frame.copy()

    names = {
        c: f"{factor}__{c}"
        for c in selected.columns
        if c != "evaluation_date"
    }

    names[score_column] = f"{factor}_score"

    selected = selected.rename(columns=names)

    panel = panel.merge(
        selected,
        on="evaluation_date",
        how="left",
        validate="one_to_one",
    )

    assert len(panel) == 410

    print(
        factor,
        "available assessments:",
        panel[f"{factor}_score"].notna().sum(),
    )


attach(
    bank,
    "bank_funding",
    "bank_funding_score",
)

attach(
    global_dollar,
    "global_dollar_funding",
    "global_dollar_score",
)

quality["bank_funding"] = (
    "Verified prior-day ALFRED weekly vintages"
)

quality["global_dollar_funding"] = (
    "Verified prior-day ALFRED weekly vintages"
)


print("\n=== DAILY RESEARCH FACTORS ===")

candidates = [
    (
        "treasury_market_activity",
        "treasury_market_activity_daily_research.csv",
        "C_score",
        "Corrected source, nominal publication timing",
    ),
    (
        "commercial_paper",
        "commercial_paper_daily_research.csv",
        "B_score",
        "Latest official history, nominal publication timing",
    ),
]

for factor, filename, column, label in candidates:

    path = REPORTS / filename

    if not path.exists():

        print(
            f"{factor}: pending — report not found: "
            f"{filename}"
        )

        continue

    frame = read_report(filename)

    if column not in frame.columns:

        print(
            f"{factor}: pending — expected column "
            f"{column} not found"
        )

        print("Available columns:", list(frame.columns))

        continue

    attach(frame, factor, column)

    quality[factor] = label


print("\n=== ALL-EIGHT-FACTOR COVERAGE ===")

for factor in WEIGHTS:

    column = f"{factor}_score"

    if column not in panel.columns:
        panel[column] = np.nan

    if factor not in quality:
        quality[factor] = "Pending integration"

    valid = panel[column].dropna()

    assert valid.between(0, 100).all(), (
        f"Invalid factor score: {factor}"
    )

    print(
        factor,
        "weight=", WEIGHTS[factor],
        "available=", len(valid),
        "missing=", len(panel)-len(valid),
    )

score_columns = [
    f"{factor}_score"
    for factor in WEIGHTS
]

panel["available_factor_count"] = (
    panel[score_columns].notna().sum(axis=1)
)

panel["available_factor_weight"] = (
    panel[score_columns].notna().mul(
        pd.Series({
            f"{factor}_score": weight
            for factor, weight in WEIGHTS.items()
        }),
        axis=1,
    ).sum(axis=1)
)

panel["all_eight_factors_available"] = (
    panel["available_factor_count"] == 8
)

# Calendar information.
# Simple calendar-day distances, not trading-day flags.

dates = pd.to_datetime(panel["evaluation_date"])

panel["calendar_year"] = dates.dt.year
panel["calendar_month"] = dates.dt.month

panel["days_to_month_end"] = (
    dates + pd.offsets.MonthEnd(0) - dates
).dt.days

panel["days_to_quarter_end"] = (
    dates + pd.offsets.QuarterEnd(0) - dates
).dt.days

panel["research_only"] = True
panel["intraday_alignment_verified"] = False
panel["integrated_composite_calculated"] = False

print("\nFactor count distribution:")

print(
    panel["available_factor_count"]
    .value_counts().sort_index()
)

print("\nAvailable weight distribution:")

print(
    panel["available_factor_weight"]
    .round(4).value_counts().sort_index()
)


print("\n=== REMAINING SOURCE INVENTORY ===")

for pattern in [
    "*system_liquidity*.csv",
    "*treasury_intermediation*.csv",
    "*publication_adjusted*.csv",
    "*commercial_paper*daily*.csv",
    "*treasury_market_activity*daily*.csv",
]:

    for path in sorted(REPORTS.glob(pattern)):

        frame = pd.read_csv(path)

        print("\nFile:", path)
        print("Rows:", len(frame))
        print("Columns:", list(frame.columns))

        if "evaluation_date" in frame.columns:

            print(
                "Assessment range:",
                frame["evaluation_date"].min(),
                frame["evaluation_date"].max(),
            )


print("\n=== SELECTED HISTORICAL ASSESSMENTS ===")

selected = [
    "2019-09-13",
    "2019-09-20",
    "2020-03-13",
    "2020-03-20",
    "2020-03-27",
    "2020-04-10",
    "2023-03-10",
    "2023-03-17",
    "2023-03-24",
    "2023-04-14",
    "2025-09-19",
    "2026-11-13",
]

print(
    panel.loc[
        panel["evaluation_date"].isin(selected),
        [
            "evaluation_date",
            *score_columns,
            "available_factor_weight",
        ],
    ].round(3).to_string(index=False)
)

# Put the main scores first, supporting diagnostics after.

front = [
    "evaluation_date",
    *score_columns,
    "available_factor_count",
    "available_factor_weight",
    "all_eight_factors_available",
]

panel = panel[
    front + [
        c for c in panel.columns
        if c not in front
    ]
]

out = REPORTS / "integrated_weekly_scaffold.csv"

panel.to_csv(out, index=False)

manifest = {
    "stage": "integrated_weekly_scaffold",
    "weekly_assessments": len(panel),
    "weights": WEIGHTS,
    "source_quality": quality,
    "source_inventory": inventory,
    "complete_eight_factor_assessments": int(
        panel["all_eight_factors_available"].sum()
    ),
    "integrated_composite_calculated": False,
    "out_of_sample_validated": False,
    "research_only": True,
    "production_changed": False,
    "panel_sha256": hashlib.sha256(
        out.read_bytes()
    ).hexdigest(),
}

manifest_path = REPORTS / (
    "integrated_weekly_scaffold_manifest.json"
)

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== SCAFFOLD COMPLETE ===")
print("Report:", out)
print("Columns:", len(panel.columns))
print("Manifest:", manifest_path)
print("SHA256:", manifest["panel_sha256"])
print("Database writes: NONE")
print("Production changes: NONE")

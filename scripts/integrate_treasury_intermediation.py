"""Integrate Treasury Intermediation into the weekly research panel."""

import hashlib
import json
import numpy as np
import pandas as pd

from pathlib import Path

R = Path("reports")

SCAFFOLD = R / "integrated_weekly_scaffold.csv"

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


assert sha256(SCAFFOLD) == (
    "d0e136e8fac6c00b18f5d068d30fd532"
    "9a5d6eb7d7812bb573a6b5e49609e8a3"
)

panel = pd.read_csv(SCAFFOLD)

assert len(panel) == 410
assert panel["evaluation_date"].is_unique
assert panel["treasury_intermediation_score"].isna().all()

calendar_path = R / (
    "treasury_intermediation_calendar_sensitivity.csv"
)

weekly_path = R / "treasury_intermediation_weekly.csv"

calendar = pd.read_csv(calendar_path)
weekly = pd.read_csv(weekly_path)

print("=== TREASURY INTERMEDIATION SOURCE COVERAGE ===")

print("Calendar rows:", len(calendar))
print(calendar["frequency"].value_counts())

print("Weekly source observations:", len(weekly))

assert len(calendar) == 2064
assert len(weekly) == 659
assert weekly["observation_date"].is_unique

daily = calendar.loc[
    calendar["frequency"].str.lower().str.strip() == "daily"
].copy()

assert len(daily) == 1969
assert daily["evaluation_date"].is_unique

selected = panel[["evaluation_date"]].merge(
    daily,
    on="evaluation_date",
    how="left",
    validate="one_to_one",
)

assert len(selected) == 410

assert selected["nominal_official_score"].notna().all()
assert selected["delayed_official_score"].notna().all()

lookup = weekly.set_index("observation_date")

# Independently reconcile both publication scenarios
# with the underlying weekly research dataset.

for prefix in ("nominal", "delayed"):

    dates = selected[f"{prefix}_observation_date"]

    reference = dates.map(lookup["official_score"])

    assert reference.notna().all()

    assert np.allclose(
        reference,
        selected[f"{prefix}_official_score"],
        atol=1e-6,
        rtol=0,
    )

    assert (
        pd.to_datetime(dates)
        < pd.to_datetime(selected["evaluation_date"])
    ).all()

    print(prefix, "source score reconciliation: PASS")

assert (
    pd.to_datetime(selected["delayed_observation_date"])
    <= pd.to_datetime(selected["nominal_observation_date"])
).all()

print("\n=== PUBLICATION SENSITIVITY ===")

difference = (
    selected["delayed_official_score"]
    - selected["nominal_official_score"]
)

changed = (
    selected["delayed_observation_date"]
    != selected["nominal_observation_date"]
)

severity_changed = (
    selected["delayed_official_severity"]
    != selected["nominal_official_severity"]
)

print("Changed observation dates:", changed.sum())
print("Changed scores:", (difference.abs() > 1e-6).sum())
print("Changed severity:", severity_changed.sum())
print("Mean absolute score difference:", difference.abs().mean())
print("Maximum absolute score difference:", difference.abs().max())
print("Maximum composite effect:", .15 * difference.abs().max())

print(selected.loc[changed, [
    "evaluation_date",
    "nominal_observation_date",
    "delayed_observation_date",
    "nominal_official_score",
    "delayed_official_score",
    "score_difference",
]].to_string(index=False))


# Attach both scenarios.

panel = panel.drop(
    columns=["treasury_intermediation_score"]
)

selected = selected.rename(columns={
    c: f"treasury_intermediation__{c}"
    for c in selected.columns
    if c != "evaluation_date"
})

panel = panel.merge(
    selected,
    on="evaluation_date",
    validate="one_to_one",
)

panel["treasury_intermediation_score"] = panel[
    "treasury_intermediation__delayed_official_score"
]

panel["treasury_intermediation__selected_anchor"] = panel[
    "treasury_intermediation__delayed_observation_date"
]

# Preserve economic diagnostics from the selected
# conservative publication scenario.

diagnostics = weekly.rename(columns={
    c: f"treasury_intermediation__weekly_{c}"
    for c in weekly.columns
})

panel = panel.merge(
    diagnostics,
    left_on="treasury_intermediation__selected_anchor",
    right_on="treasury_intermediation__weekly_observation_date",
    how="left",
    validate="many_to_one",
)

assert len(panel) == 410

assert np.allclose(
    panel["treasury_intermediation_score"],
    panel["treasury_intermediation__weekly_official_score"],
    atol=1e-6,
    rtol=0,
)

panel["treasury_intermediation__source_age_days"] = (
    pd.to_datetime(panel["evaluation_date"])
    - pd.to_datetime(
        panel["treasury_intermediation__selected_anchor"]
    )
).dt.days

panel["treasury_intermediation__selected_method"] = (
    "conservative_publication_scenario"
)

panel["treasury_intermediation__exact_pit_verified"] = False

print("\n=== TREASURY INTERMEDIATION DISTRIBUTION ===")

v = panel["treasury_intermediation_score"]

print("Assessments:", v.notna().sum())
print("Mean:", v.mean())
print("Standard deviation:", v.std(ddof=0))
print("Maximum:", v.max())
print("Scores >=50:", (v >= 50).sum())

print("\nSelected source ages:")

print(
    panel["treasury_intermediation__source_age_days"]
    .value_counts().sort_index()
)

print("\nCross-regime windows:")

print(
    panel["treasury_intermediation__weekly_cross_regime_window"]
    .value_counts()
)


# Recalculate numerical availability.
# Availability is not equivalent to verified freshness.

weights = {
    "funding_conditions_score": .20,
    "system_liquidity_score": .15,
    "repo_market_pressure_score": .15,
    "treasury_intermediation_score": .15,
    "treasury_market_activity_score": .10,
    "commercial_paper_score": .08,
    "bank_funding_score": .10,
    "global_dollar_funding_score": .07,
}

columns = list(weights)

for c in columns:
    assert panel[c].dropna().between(0, 100).all()

panel["available_factor_count"] = (
    panel[columns].notna().sum(axis=1)
)

panel["available_factor_weight"] = (
    panel[columns].notna()
    .mul(pd.Series(weights), axis=1)
    .sum(axis=1)
)

panel["all_eight_factors_available"] = (
    panel["available_factor_count"] == 8
)

print("\n=== INTEGRATED COVERAGE ===")

for c in columns:
    print(c, panel[c].notna().sum())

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


# Identify the remaining Repo observation gap.

print("\n=== MISSING REPO ASSESSMENTS ===")

missing_repo = panel.loc[
    panel["repo_market_pressure_score"].isna(),
    "evaluation_date",
]

print(missing_repo.to_string(index=False))

daily_repo = pd.read_csv(
    R / "funding_repo_daily_research.csv"
)

print(daily_repo.loc[
    daily_repo["evaluation_date"].isin(missing_repo),
    [
        "evaluation_date",
        "repo_anchor",
        "repo_status",
        "repo_error",
    ]
].to_string(index=False))


# Preserve CP numerical scores but identify the
# provisional research freshness limitation.

cp_lag = panel[
    "commercial_paper__B_additional_lag_business_days"
]

panel["commercial_paper__candidate_freshness_usable"] = (
    cp_lag.notna() & (cp_lag <= 2)
)

print("\n=== COMMERCIAL PAPER FRESHNESS ===")

print("Numerically available:", panel[
    "commercial_paper_score"
].notna().sum())

print("Within candidate additional lag limit:", (
    panel["commercial_paper__candidate_freshness_usable"]
    .sum()
))

print("Outside candidate limit:", (
    ~panel["commercial_paper__candidate_freshness_usable"]
).sum())


print("\n=== SELECTED HISTORICAL ASSESSMENTS ===")

selected_dates = [
    "2019-06-14",
    "2019-09-13",
    "2019-09-20",
    "2020-03-13",
    "2020-03-20",
    "2020-03-27",
    "2020-04-10",
    "2023-03-10",
    "2023-03-17",
    "2023-03-24",
    "2025-09-19",
    "2025-12-26",
    "2026-01-02",
    "2026-11-13",
]

print(panel.loc[
    panel["evaluation_date"].isin(selected_dates),
    [
        "evaluation_date",
        *columns,
        "available_factor_weight",
    ]
].round(3).to_string(index=False))

front = [
    "evaluation_date",
    *columns,
    "available_factor_count",
    "available_factor_weight",
    "all_eight_factors_available",
]

panel = panel[
    front + [c for c in panel.columns if c not in front]
]

out = R / "integrated_weekly_seven_factors.csv"

panel.to_csv(out, index=False)

manifest = {
    "stage": "seven_factor_integration",
    "assessments": len(panel),
    "columns": len(panel.columns),
    "weights": weights,
    "treasury_intermediation_method":
        "conservative_publication_scenario",
    "treasury_intermediation_exact_pit_verified": False,
    "treasury_intermediation_anchor_changes": int(changed.sum()),
    "treasury_intermediation_severity_changes": int(
        severity_changed.sum()
    ),
    "source_checksums": {
        str(path): sha256(path)
        for path in (SCAFFOLD, calendar_path, weekly_path)
    },
    "panel_sha256": sha256(out),
    "complete_seven_factor_assessments": int(
        (panel["available_factor_count"] == 7).sum()
    ),
    "integrated_composite_calculated": False,
    "research_only": True,
    "production_changed": False,
}

manifest_path = R / (
    "integrated_weekly_seven_factors_manifest.json"
)

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== SEVEN-FACTOR PANEL COMPLETE ===")
print("Report:", out)
print("Columns:", len(panel.columns))
print("Manifest:", manifest_path)
print("SHA256:", sha256(out))
print("Database writes: NONE")
print("Production changes: NONE")

"""Eight-factor integrated weekly research panel.

Preserves missing observations and methodological alternatives.
No production changes or database writes.
"""

import json
import hashlib
import numpy as np
import pandas as pd

from pathlib import Path

R = Path("reports")

SEVEN = R / "integrated_weekly_seven_factors.csv"
SYSTEM = R / "system_liquidity_weekly_pit_research.csv"

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert sha256(SEVEN) == (
    "44b26b703a6b42e74cfc0fcb708b9d6"
    "f1f9b8bac59d26d483ab16dcec73e3f76"
)

system_manifest = json.loads(
    (R / "system_liquidity_weekly_pit_manifest.json")
    .read_bytes()
)

assert sha256(SYSTEM) == system_manifest["report_sha256"]

panel = pd.read_csv(SEVEN)
system = pd.read_csv(SYSTEM)

assert len(panel) == len(system) == 410
assert panel["evaluation_date"].is_unique
assert system["evaluation_date"].is_unique

assert set(panel["evaluation_date"]) == set(
    system["evaluation_date"]
)

assert panel["system_liquidity_score"].isna().all()

panel = panel.drop(columns=["system_liquidity_score"])

system = system.rename(columns={
    c: f"system_liquidity__{c}"
    for c in system.columns
    if c != "evaluation_date"
})

panel = panel.merge(
    system,
    on="evaluation_date",
    validate="one_to_one",
).sort_values("evaluation_date").reset_index(drop=True).copy()

panel["system_liquidity_score"] = panel[
    "system_liquidity__D_score"
]

weights = pd.Series({
    "funding_conditions_score": .20,
    "system_liquidity_score": .15,
    "repo_market_pressure_score": .15,
    "treasury_intermediation_score": .15,
    "treasury_market_activity_score": .10,
    "commercial_paper_score": .08,
    "bank_funding_score": .10,
    "global_dollar_funding_score": .07,
})

assert abs(weights.sum()-1) < 1e-9

columns = list(weights.index)

scores = panel[columns].copy()

for c in columns:
    assert scores[c].dropna().between(0,100).all()

complete = scores.notna().all(axis=1)

# Require all eight scores.
# Never renormalize the remaining weights.

composite_d = scores.mul(weights).sum(
    axis=1, min_count=8
)

alternative_b = scores.copy()

alternative_b["system_liquidity_score"] = panel[
    "system_liquidity__B_score"
]

composite_b = alternative_b.mul(weights).sum(
    axis=1, min_count=8
)

nominal_ti = scores.copy()

nominal_ti["treasury_intermediation_score"] = panel[
    "treasury_intermediation__nominal_official_score"
]

composite_nominal = nominal_ti.mul(weights).sum(
    axis=1, min_count=8
)

assert composite_d.notna().equals(complete)

features = pd.DataFrame(index=panel.index)

features["available_factor_count"] = scores.notna().sum(axis=1)

features["available_factor_weight"] = (
    scores.notna().mul(weights).sum(axis=1)
)

features["all_eight_factors_available"] = complete

features["research_composite_D"] = composite_d
features["research_composite_B"] = composite_b

features["research_composite_D_nominal_TI"] = (
    composite_nominal
)

features["system_methodology_effect"] = (
    composite_d - composite_b
)

features["TI_publication_effect"] = (
    composite_d - composite_nominal
)

features["integrated_composite_calculated"] = complete

# Initial breadth measures.
# Do not calculate breadth on incomplete assessments.

for threshold in [25, 50, 75]:

    elevated = scores >= threshold

    features[f"factor_count_ge_{threshold}"] = (
        elevated.sum(axis=1).where(complete)
    )

    features[f"weighted_breadth_ge_{threshold}"] = (
        elevated.mul(weights).sum(axis=1).where(complete)
    )

features["maximum_factor_score"] = (
    scores.max(axis=1).where(complete)
)

features["cross_factor_dispersion"] = (
    scores.std(axis=1, ddof=0).where(complete)
)

# Preserve the candidate CP freshness limitation.
# This is not a final production freshness rule.

cp_usable = panel[
    "commercial_paper__candidate_freshness_usable"
].eq(True)

features["complete_and_candidate_CP_usable"] = (
    complete & cp_usable
)

features["research_only"] = True
features["intraday_alignment_verified"] = False
features["full_composite_exact_PIT_verified"] = False

panel = pd.concat([
    panel.drop(
        columns=[
            c for c in features.columns
            if c in panel.columns
        ]
    ),
    features,
], axis=1).copy()

print("=== INTEGRATED EIGHT-FACTOR COVERAGE ===")

for c in columns:
    print(c, panel[c].notna().sum())

print("Complete assessments:", complete.sum())

print("\nIncomplete assessments:")

print(panel.loc[
    ~complete,
    ["evaluation_date", *columns, "available_factor_weight"],
].to_string(index=False))

print("\nComplete and CP freshness usable:", (
    complete & cp_usable
).sum())

print("\n=== COMPOSITE DISTRIBUTION ===")

for c in [
    "research_composite_D",
    "research_composite_B",
    "research_composite_D_nominal_TI",
]:

    v = panel[c].dropna()

    print(
        c,
        "count=", len(v),
        "mean=", round(v.mean(),4),
        "std=", round(v.std(ddof=0),4),
        "median=", round(v.median(),4),
        "p90=", round(v.quantile(.90),4),
        "p95=", round(v.quantile(.95),4),
        "maximum=", round(v.max(),4),
    )

print("\n=== FACTOR SCORE CORRELATIONS ===")

print(
    scores.loc[complete]
    .corr(method="pearson")
    .round(3).to_string()
)

print("\n=== HIGHEST INTEGRATED COMPOSITE SCORES ===")

display = [
    "evaluation_date",
    "research_composite_D",
    "research_composite_B",
    *columns,
    "factor_count_ge_50",
]

print(
    panel.nlargest(25, "research_composite_D")[display]
    .round(3).to_string(index=False)
)

print("\n=== JUNE-SEPTEMBER 2019 ===")

print(panel.loc[
    panel["evaluation_date"].between(
        "2019-06-01", "2019-09-30"
    ),
    display,
].round(3).to_string(index=False))

print("\n=== JUNE-OCTOBER 2023 ===")

print(panel.loc[
    panel["evaluation_date"].between(
        "2023-06-01", "2023-10-31"
    ),
    display,
].round(3).to_string(index=False))

front = [
    "evaluation_date",
    "research_composite_D",
    "research_composite_B",
    "research_composite_D_nominal_TI",
    *columns,
    "available_factor_count",
    "available_factor_weight",
    "all_eight_factors_available",
]

panel = panel[
    front + [c for c in panel.columns if c not in front]
]

out = R / "integrated_weekly_research_panel.csv"

panel.to_csv(out, index=False)

manifest = {
    "stage": "integrated_eight_factor_research",
    "assessments": len(panel),
    "complete_assessments": int(complete.sum()),
    "complete_and_candidate_CP_usable": int(
        (complete & cp_usable).sum()
    ),
    "weights": weights.to_dict(),
    "system_liquidity_model": "D",
    "alternative_system_liquidity_model": "B",
    "treasury_intermediation_method":
        "conservative_publication_scenario",
    "missing_scores_imputed": False,
    "weights_renormalized": False,
    "full_composite_exact_PIT_verified": False,
    "out_of_sample_validated": False,
    "production_changed": False,
    "research_only": True,
    "source_checksums": {
        str(SEVEN): sha256(SEVEN),
        str(SYSTEM): sha256(SYSTEM),
    },
    "panel_sha256": sha256(out),
}

manifest_path = R / "integrated_weekly_research_manifest.json"

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== INTEGRATED PANEL COMPLETE ===")
print("Report:", out)
print("Rows:", len(panel))
print("Columns:", len(panel.columns))
print("SHA256:", sha256(out))
print("Manifest:", manifest_path)
print("Database writes: NONE")
print("Production changes: NONE")

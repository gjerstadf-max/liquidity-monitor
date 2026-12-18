"""Enrich historical analogue context with economic evidence."""

import hashlib
import json
import numpy as np
import pandas as pd

from pathlib import Path
from collections import Counter

R = Path("reports")

CONTEXT = R / "historical_analogue_context.jsonl"
PANEL = R / "integrated_weekly_research_panel.csv"
DAILY = R / "funding_repo_daily_research.csv"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert sha(CONTEXT) == (
    "09f9b0a7eb91ff2dece22a51df23b7839"
    "9c5c37e6e661ff680daf3ef8c96efe5"
)

assert sha(PANEL) == (
    "aab03e8063fedc728e0c510a66e3127"
    "013205c758a55904ad839784845f131f5"
)

contexts = [
    json.loads(line)
    for line in CONTEXT.read_text().splitlines()
    if line.strip()
]

panel = pd.read_csv(PANEL).set_index("evaluation_date")

daily = pd.read_csv(DAILY).set_index("evaluation_date")

assert len(contexts) == len(panel) == 410
assert panel.index.is_unique
assert daily.index.is_unique

assert {
    c["assessment_date"] for c in contexts
} == set(panel.index)

weights = {
    "funding_conditions": .20,
    "system_liquidity": .15,
    "repo_market_pressure": .15,
    "treasury_intermediation": .15,
    "treasury_market_activity": .10,
    "commercial_paper": .08,
    "bank_funding": .10,
    "global_dollar_funding": .07,
}

def clean(v):

    if pd.isna(v):
        return None

    if isinstance(v, np.generic):
        v = v.item()

    if isinstance(v, float):

        assert np.isfinite(v)

        return round(v, 6)

    return v


# Explicitly selected daily funding and repo evidence.

daily_fields = {

    "funding_conditions": [
        "funding_anchor",
        "funding_spread_bp",
        "funding_zscore",
        "funding_status",
    ],

    "repo_market_pressure": [
        "repo_anchor",
        "repo_funding",
        "repo_segmentation",
        "repo_dispersion",
        "repo_convergence",
        "repo_internal_only",
        "sofr_obfr_bp",
        "sofr_tgcr_bp",
        "sofr_bgcr_bp",
        "sofr_iqr_bp",
        "sofr_upper_tail_bp",
        "repo_status",
        "repo_error",
    ],
}

for fields in daily_fields.values():

    assert set(fields) <= set(daily.columns)


# Selected factor diagnostics from the integrated panel.
# Missing optional columns are reported, never invented.

fields = {

    "system_liquidity": [
        "pit_anchor",
        "pit_weeks",
        "source_age_days",
        "D_proxy",
        "D_percentile",
        "D_change_4w",
        "D_change_13w",
        "B_score",
        "cash_available",
        "cash_cash_flow_flag",
        "cash_joint_4w_billions",
        "cash_joint_13w_billions",
    ],

    "treasury_intermediation": [
        "selected_anchor",
        "source_age_days",
        "nominal_official_score",
        "delayed_official_score",
        "weekly_regime",
        "weekly_cross_regime_window",
        "weekly_official_balance_score",
        "weekly_official_load_score",
        "weekly_official_friction_score",
        "weekly_official_positions_billions",
        "weekly_official_transactions_billions",
        "weekly_official_total_fails_billions",
        "exact_pit_verified",
    ],

    "treasury_market_activity": [
        "C_gross_supply_billions",
        "C_supply_z",
        "C_absorption_pressure",
        "C_absorption_z",
        "C_auctions_used",
        "auction_vintage_verified",
        "announcement_vintage_verified",
    ],

    "commercial_paper": [
        "B_anchor",
        "B_spread_bp",
        "B_spread_change_5obs_bp",
        "B_spread_change_20obs_bp",
        "B_zscore",
        "B_additional_lag_business_days",
        "candidate_freshness_usable",
    ],

    "bank_funding": [
        "primary_date",
        "deposit_date",
        "primary_age_days",
        "deposit_age_days",
        "primary_credit_bn",
        "primary_credit_ratio_pct",
        "small_4w_pct",
        "large_4w_pct",
        "relative_4w_pp",
        "primary_only_score",
        "deposit_only_score",
    ],

    "global_dollar_funding": [
        "swap_date",
        "fima_date",
        "swap_age_days",
        "fima_age_days",
        "fima_applicable",
        "swap_bn",
        "fima_bn",
        "swap_change_4w_bn",
        "fima_change_4w_bn",
    ],
}

missing_optional = []

for factor, names in fields.items():

    for name in names:

        column = f"{factor}__{name}"

        if column not in panel.columns:

            missing_optional.append(column)

print("=== UNAVAILABLE OPTIONAL FIELDS ===")

for name in missing_optional:
    print(name)

if not missing_optional:
    print("None")


def candidate_flag(level, change):

    if level is None or change is None:
        return "not_evaluable"

    if level >= 40 and change >= 20:
        return "present"

    return "absent"


output = []

for context in contexts:

    day = context["assessment_date"]

    row = panel.loc[day]
    market = daily.loc[day]

    assessment = context["current_assessment"]

    scores = assessment["factor_scores"]
    changes = assessment["factor_changes_4w"]

    # Reconcile scores and composite.

    contributions = {}

    for factor, weight in weights.items():

        value = scores[factor]

        actual = clean(row[f"{factor}_score"])

        if value is None:

            assert actual is None

            contributions[factor] = None

        else:

            assert abs(value-actual) < 2e-6

            contributions[factor] = round(
                value * weight, 6
            )

    if assessment["composite"] is not None:

        assert all(
            v is not None
            for v in contributions.values()
        )

        assert abs(
            sum(contributions.values())
            - assessment["composite"]
        ) < 1e-5

    evidence = {}

    for factor, names in daily_fields.items():

        evidence[factor] = {
            name: clean(market[name])
            for name in names
        }

    for factor, names in fields.items():

        evidence[factor] = {}

        for name in names:

            column = f"{factor}__{name}"

            if column in panel.columns:

                evidence[factor][name] = clean(
                    row[column]
                )

    internal_repo = evidence[
        "repo_market_pressure"
    ]["repo_internal_only"]

    system_score = scores["system_liquidity"]

    if system_score is None or internal_repo is None:

        convergence = "not_evaluable"

    else:

        convergence = (
            "present"
            if system_score >= 50
            and internal_repo >= 40
            else "absent"
        )

    context["economic_evidence"] = evidence

    context["composite_contributions"] = (
        contributions
    )

    context["composite_weights"] = weights

    context["vulnerability_diagnostics"] = {

        "system_liquidity_elevated_and_rising":
            candidate_flag(
                system_score,
                changes["system_liquidity"],
            ),

        "system_liquidity_repo_convergence":
            convergence,

        "research_only": True,

        "validated_warning_rule": False,

        "matched_control_research": {
            "signal_frequency_pct": 20.69,
            "matched_control_frequency_pct": 19.07,
            "persistent_episodes_captured": 4,
            "reachable_persistent_episodes": 6,
        },
    }

    context["evidence_limitations"] = {

        "missing_optional_fields": missing_optional,

        "policy_regime_comparison_available": False,

        "historical_analogue_evaluation": {
            "persistent_pressure":
                "Some retrospective improvement "
                "over recent history baseline.",

            "acute_pressure":
                "Underperformed recent history baseline.",

            "peak_spread":
                "Underperformed recent history baseline.",
        },

        "all_factor_vintages_verified": False,

        "historical_context_is_not_forecast": True,
    }

    output.append(context)


out = R / "historical_liquidity_ai_evidence.jsonl"

with out.open("w") as f:

    for context in output:

        f.write(json.dumps(
            context,
            allow_nan=False,
        ) + "\n")

print("\n=== AI EVIDENCE COVERAGE ===")

print("Assessments:", len(output))

print("\nLiquidity vulnerability diagnostic:")

print(Counter(
    c["vulnerability_diagnostics"][
        "system_liquidity_elevated_and_rising"
    ]
    for c in output
))

print("\nLiquidity-repo convergence:")

print(Counter(
    c["vulnerability_diagnostics"][
        "system_liquidity_repo_convergence"
    ]
    for c in output
))

print("\n=== LATEST ECONOMIC EVIDENCE ===")

print(json.dumps(
    output[-1]["economic_evidence"],
    indent=2,
    allow_nan=False,
))

manifest = {
    "assessments": len(output),
    "research_only": True,
    "AI_called": False,
    "production_changed": False,
    "missing_optional_fields": missing_optional,
    "source_checksums": {
        str(p): sha(p)
        for p in (CONTEXT, PANEL, DAILY)
    },
    "evidence_sha256": sha(out),
}

manifest_path = R / (
    "historical_liquidity_ai_evidence_manifest.json"
)

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== COMPLETE ===")
print("Report:", out)
print("SHA256:", sha(out))
print("Manifest:", manifest_path)
print("Database writes: NONE")
print("AI calls: NONE")
print("Production changes: NONE")

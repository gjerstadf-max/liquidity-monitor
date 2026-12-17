"""Freeze Treasury Market Activity research baseline."""

import hashlib
import json
import subprocess

from pathlib import Path
from datetime import datetime, timezone

import pandas as pd


def sha256(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()


evidence = {
    "data/treasury_auction_evidence_20261217T164444Z.json":
        "d561188a447d16c2a29f7435cf4d413e"
        "65642ad6f741d74559273aaa7cb68c16",

    "data/treasury_source_transition_20261217T164936Z.json":
        "c50903a751216e745af2d91ca032a6f"
        "0999fb0a883362893fb59a24af965620b",

    "data/treasury_fiscaldata_v2_full_20261217T165949Z.json":
        "8367d3785935fc08846bc1f6bd50c7f"
        "77826ba35d29974ea9194e6cfbcf9f535",

    "data/treasury_v2_shadow_20261217T170430Z.json":
        "5c93ab2aa8061088ce35ac15dea207d"
        "38384d2537b9976e9a23a1b4bd64debe6",
}

for path, expected in evidence.items():
    assert sha256(path) == expected, path


reports = [
    "reports/treasury_auction_source_audit.csv",
    "reports/treasury_fiscaldata_v2_audit.csv",
    "reports/treasury_fiscaldata_v2_full_audit.csv",
    "reports/treasury_market_activity_monthly_research.csv",
    "reports/treasury_market_activity_daily_research.csv",
    "reports/treasury_activity_cross_factor_research.csv",
    "reports/treasury_activity_episodes.csv",
    "reports/treasury_activity_forward_outcomes.csv",
]

daily = pd.read_csv(reports[4])
monthly = pd.read_csv(reports[3])
episodes = pd.read_csv(reports[6])
audit = pd.read_csv(reports[2])

assert len(daily) == 1969
assert len(monthly) == 95
assert monthly["A_baseline_difference"].abs().max() == 0
assert len(audit) == 20307
assert (audit["status"] == "exact_match").all()
assert len(episodes) == 12

assert sha256(reports[4]) == (
    "bc89bd129e7de88b2b3af5cda14639d6e"
    "e74f572d7b464865e4bf14a597a972f"
)

eligible = episodes.loc[
    episodes["prior_funding_orderly"]
    & episodes["complete_forward_window"]
]

assert len(eligible) == 10

assert int(eligible["event_next_5"].sum()) == 1
assert int(eligible["event_next_10"].sum()) == 2
assert int(eligible["event_next_20"].sum()) == 3

manifest = {
    "factor": "Treasury Market Activity",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "base_revision": subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True,
    ).strip(),

    "factor_weight": 0.10,
    "scoring_methodology_changed": False,
    "preferred_research_model": "C",
    "monthly_baseline_matches": 95,
    "daily_assessments": 1969,

    "historical_auction_matches": 2901,
    "historical_core_field_matches": 20307,
    "core_field_discrepancies": 0,
    "bidder_reconciliations": 2908,
    "bidder_reconciliation_failures": 0,

    "treasurydirect_missing_records": 38,
    "fiscaldata_v2_recovered_records": 38,
    "additional_historical_auction": {
        "cusip": "912797UM7",
        "auction_date": "2026-10-22",
        "issue_date": "2026-10-26",
        "offering_billions": 25,
        "cash_management_bill": True,
    },

    "daily_models": {
        label: {
            "mean": float(daily[f"{label}_score"].mean()),
            "std": float(daily[f"{label}_score"].std(ddof=0)),
            "maximum": float(daily[f"{label}_score"].max()),
            "scores_ge_50": int(
                (daily[f"{label}_score"] >= 50).sum()
            ),
        }
        for label in ("A", "B", "C")
    },

    "elevated_episodes": 12,
    "eligible_episode_onsets": 10,
    "episode_events_5": 1,
    "episode_events_10": 2,
    "episode_events_20": 3,

    "auction_vintage_verified": False,
    "announcement_vintage_verified": False,
    "actual_publication_timestamps_verified": False,
    "early_warning_effectiveness_established": False,
    "out_of_sample_validation_completed": False,
    "production_model_changed": False,
    "production_source_migrated": False,
    "research_only": True,

    "pending_operational_improvements": [
        "Integrate FiscalData V2 into production refresh",
        "Capture auction revisions and source provenance",
        "Validate expected auction coverage",
        "Separate pricing diagnostic availability",
        "Splice IOER and IORB by effective date",
        "Validate day-based regular bill term classifications",
        "Reconcile total accepted amount definitions",
        "Validate maturity estimates and net financing",
    ],

    "evidence_checksums": evidence,
    "report_checksums": {
        path: sha256(path) for path in reports
    },
}

out = Path(
    "reports/treasury_market_activity_manifest.json"
)

out.write_text(json.dumps(manifest, indent=2) + "\n")

print(out.read_text())
print("Database writes: NONE")
print("Production changes: NONE")

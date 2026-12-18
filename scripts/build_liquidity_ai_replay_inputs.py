"""Prepare historical AI replay inputs without
full-sample performance statistics.
"""

import json
import hashlib

from datetime import date
from pathlib import Path

R = Path("reports")

SOURCE = R / "historical_liquidity_ai_evidence.jsonl"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

assert sha(SOURCE) == (
    "564074cef702f322bbcd340ef8a8a81d"
    "2b6c1180cd5f99c8e00ca32b31064f5c"
)

rows = [
    json.loads(line)
    for line in SOURCE.read_text().splitlines()
    if line.strip()
]

assert len(rows) == 410

dates = [
    date.fromisoformat(r["assessment_date"])
    for r in rows
]

assert dates == sorted(set(dates))

for i, row in enumerate(rows):

    # Remove retrospective full-sample statistics.

    row["vulnerability_diagnostics"].pop(
        "matched_control_research"
    )

    row["evidence_limitations"].pop(
        "historical_analogue_evaluation"
    )

    historical = row["historical_context"]

    matches = historical["analogues"]

    if matches:

        assert i >= 4

        feature_start = dates[i-4]

        for match in matches:

            outcome_end = date.fromisoformat(
                match["outcome_end"]
            )

            assert outcome_end < feature_start

        ordered = sorted(
            matches,
            key=lambda m: m["feature_start"],
        )

        for previous, current in zip(
            ordered, ordered[1:]
        ):
            assert (
                previous["outcome_end"]
                < current["feature_start"]
            )

    row["replay_metadata"] = {
        "historical_replay": True,
        "full_sample_performance_removed": True,
        "retrospectively_designed_methodology": True,
        "prospective_validation": False,
        "external_historical_knowledge_permitted": False,
    }

    row["interpretation_constraints"].extend([
        "Interpret only the supplied evidence.",
        "Do not use knowledge of subsequent events.",
        "Do not assume that a vulnerability diagnostic "
        "is a validated early-warning rule.",
        "A historical comparison is not a forecast.",
    ])

OUT = R / "historical_liquidity_ai_replay_inputs.jsonl"

with OUT.open("w") as f:

    for row in rows:

        f.write(json.dumps(
            row,
            allow_nan=False,
        ) + "\n")

print("=== HISTORICAL AI REPLAY INPUTS ===")
print("Assessments:", len(rows))
print("Full-sample performance statistics removed")
print("Analogue chronology: VERIFIED")
print("Report:", OUT)
print("SHA256:", sha(OUT))
print("Original evidence unchanged")
print("AI calls: NONE")
print("Database writes: NONE")
print("Production changes: NONE")

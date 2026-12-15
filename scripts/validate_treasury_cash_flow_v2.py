#!/usr/bin/env python3
"""Read-only replay of the user's existing 94-month Treasury cash-flow CSV.

Usage (from repo root):
  PYTHONPATH="$PWD" ../liquidity-monitor/.venv/bin/python \\
      scripts/validate_treasury_cash_flow_v2.py

No FRED calls, database writes, or model changes.
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from backend.scoring.treasury_cash_flow_v2 import assess_treasury_cash_flow_v2

INPUT = Path("reports/tga_cash_flow_diagnostic.csv")
EXPECTED_FLAGS = {
    "2022-01-14", "2022-02-11", "2022-05-13", "2023-07-14",
    "2025-09-12", "2025-10-10", "2025-11-14",
}


def regime(score: float) -> str:
    return "Stressed" if score >= 25 else "Watch" if score >= 15 else "Normal"


def main() -> None:
    if not INPUT.exists():
        raise SystemExit(f"Missing {INPUT}")
    with INPUT.open(newline="") as f:
        rows = sorted(csv.DictReader(f), key=lambda row: row["date"])
    if not rows:
        raise SystemExit("No observations in input CSV")

    flagged_dates: set[str] = set()
    regimes: Counter[str] = Counter()
    for r in rows:
        outcome = assess_treasury_cash_flow_v2(
            tga_change_4w_billions=float(r["tga4"]),
            reserves_change_4w_billions=float(r["reserve4"]),
            tga_change_13w_billions=float(r["tga13"]),
            reserves_change_13w_billions=float(r["reserve13"]),
        )
        if (abs(outcome.joint_4w_billions - float(r["joint4"])) > 1e-6
                or abs(outcome.joint_13w_billions - float(r["joint13"])) > 1e-6):
            raise RuntimeError(f"Underlying joint-pressure mismatch on {r['date']}")
        if outcome.cash_flow_flag:
            flagged_dates.add(r["date"])
            classification = regime(float(r["composite_d"]))
            regimes[classification] += 1
            print(
                f"{r['date']}: joint4={outcome.joint_4w_billions:.1f}B "
                f"joint13={outcome.joint_13w_billions:.1f}B "
                f"composite={float(r['composite_d']):.2f} {classification}"
            )

    print(f"\nFlagged: {len(flagged_dates)}/{len(rows)} ({100 * len(flagged_dates) / len(rows):.1f}%)")
    print("Classification split:", dict(regimes))
    if len(rows) == 94 and flagged_dates != EXPECTED_FLAGS:
        raise RuntimeError(
            "Flags differ from the seven observed calibration dates. "
            f"Missing={sorted(EXPECTED_FLAGS-flagged_dates)}, "
            f"unexpected={sorted(flagged_dates-EXPECTED_FLAGS)}"
        )
    print("Read-only historical diagnostic validation passed.")


if __name__ == "__main__":
    main()

"""Read-only local historical integration checks for v1 shadow calibration.

Prerequisite: historical ALFRED vintages are backfilled in data/liquidity.db.
Run from scoring worktree with PYTHONPATH set to the worktree directory.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.metrics.commercial_paper import get_session
from backend.scoring.calibration_v1 import assess_pressure_v1
from backend.scoring.service import calculate_pressure_score


EVENTS = [
    ("Sep 2019 repo", date(2019, 9, 18), 42.73635, "Stressed", {"Acute Funding Conditions"}),
    ("Mar 2020 broad", date(2020, 3, 27), 29.80746, "Stressed", {"Multi-Factor Pressure"}),
    ("Mar 2023 banking", date(2023, 3, 17), 20.50, "Watch", {"Acute Bank Funding"}),
    ("Oct 2025 funding", date(2025, 10, 31), 46.83, "Stressed", {
        "Acute Funding Conditions", "Multi-Factor Pressure", "Severe Liquidity-Stock Pressure"
    }),
    ("Nov 2026 month-end", date(2026, 12, 1), 34.0976134, "Stressed", {"Acute Funding Conditions"}),
]


def main() -> None:
    expected_db = Path("data/liquidity.db").resolve()
    with get_session() as session:
        url = session.get_bind().url
        if url.get_backend_name() != "sqlite" or Path(url.database).resolve() != expected_db:
            raise SystemExit("This integration check must target local data/liquidity.db")

    print("Verified local database:", expected_db)
    print("Read-only scoring integration test; no production changes.\n")
    failures = 0
    for label, evaluation, expected_score, expected_class, required_alerts in EVENTS:
        report = calculate_pressure_score(as_of_date=evaluation, strict=False)
        assessment = assess_pressure_v1(report)
        alert_names = {a.title for a in assessment.alerts}
        ok = (
            assessment.complete
            and assessment.score is not None
            and abs(assessment.score - expected_score) <= 0.15
            and assessment.classification == expected_class
            and required_alerts.issubset(alert_names)
        )
        print(f"{label:20} {str(evaluation)} "
              f"score={str(round(assessment.score, 2)) if assessment.score is not None else 'MISSING':>7} "
              f"status={assessment.classification:11} "
              f"{'PASS' if ok else 'FAIL'}")
        print("   Alerts:", ", ".join(sorted(alert_names)) or "none")
        if not ok:
            failures += 1
            print(f"   Expected: {expected_score:.2f}, {expected_class}, "
                  f"required {sorted(required_alerts)}; coverage={assessment.coverage:.0%}")

    if failures:
        raise SystemExit(f"{failures} validation case(s) failed")
    print("\nAll five historical v1 integration checks passed.")


if __name__ == "__main__":
    main()

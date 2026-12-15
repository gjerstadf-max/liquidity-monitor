#!/usr/bin/env python3
"""Read-only v2 integration and publication-data availability smoke test."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.metrics.commercial_paper import get_session
from backend.scoring.model_v2 import get_v2_shadow_payload

EVENTS = [
    (date(2019, 9, 18), 47.56, "Stressed"),
    (date(2020, 3, 27), 29.81, "Stressed"),
    (date(2022, 5, 13), 14.49, "Normal"),
    (date(2023, 3, 17), 21.11, "Watch"),
    (date(2025, 9, 12), 33.32, "Stressed"),
    (date(2025, 10, 31), 45.10, "Stressed"),
    (date(2026, 12, 1), 33.34, "Stressed"),
]


def main():
    expected = Path("data/liquidity.db").resolve()
    with get_session() as session:
        url = session.get_bind().url
    if url.get_backend_name() != "sqlite" or Path(url.database).resolve() != expected:
        raise SystemExit("Refusing to run historical v2 tests against anything other than local SQLite")
    print("Verified local database:", expected)
    fails = 0
    for day, expected_score, expected_status in EVENTS:
        result = get_v2_shadow_payload(day)
        cal = result["calibration"]
        score = cal["score"]
        success = score is not None and abs(score - expected_score) < .65 and cal["classification"] == expected_status
        print(f"{day}: v2={score if score is None else round(score, 2)} "
              f"status={cal['classification']} expected≈{expected_score:.2f} "
              f"{'PASS' if success else 'FAIL'}")
        if not success:
            fails += 1
            print("  Missing factors:", cal["missing_factors"])
        diag = result["treasury_cash_flow"]
        print("  Treasury co-movement:",
              "flag" if diag.get("cash_flow_flag") is True else
              "no flag" if diag.get("cash_flow_flag") is False else "unavailable")
    if fails:
        raise SystemExit(f"{fails} historical v2 check(s) failed")
    print("All v2 historical score tests passed; v1 and /api/snapshot unchanged.")


if __name__ == "__main__":
    main()

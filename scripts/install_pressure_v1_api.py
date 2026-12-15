#!/usr/bin/env python3
"""Safely append the read-only Liquidity Pressure Score v1 API route.

Run from liquidity-monitor scoring worktree. Makes a backup, refuses to
overwrite existing routes, and never changes /api/snapshot behavior.
"""
from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path
import shutil

ROUTE_PATH = Path("backend/api/routes.py")
ROUTE_MARKER = '@router.get("/pressure/v1")'
APPEND = '''

# =============================================================
# LIQUIDITY PRESSURE SCORE v1 — SHADOW / READ ONLY
# Kept separate from /api/snapshot so a scoring issue cannot
# prevent the existing dashboard snapshot from loading.
# =============================================================

@router.get("/pressure/v1")
def get_liquidity_pressure_v1():
    """Current eight-factor numerical assessment (research/shadow)."""
    from datetime import datetime, timezone
    from backend.scoring.calibration_v1 import assess_pressure_v1
    from backend.scoring.service import calculate_pressure_score

    report = calculate_pressure_score(strict=False)
    assessment = assess_pressure_v1(report)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "calibration": assessment.to_dict(),
    }
'''


def main() -> None:
    if not ROUTE_PATH.is_file():
        raise SystemExit("Expected backend/api/routes.py. Run from the scoring worktree.")
    for required in (
        Path("backend/scoring/calibration_v1.py"),
        Path("backend/scoring/service.py"),
    ):
        if not required.is_file():
            raise SystemExit(f"Missing required module: {required}")
    original = ROUTE_PATH.read_text(encoding="utf-8")
    if ROUTE_MARKER in original or "def get_liquidity_pressure_v1(" in original:
        print("Pressure v1 endpoint already present; no files changed.")
        return
    if '@router.get("/snapshot")' not in original or "router = APIRouter(" not in original:
        raise SystemExit("Unexpected routes.py layout; no files changed.")
    proposed = original.rstrip() + "\n" + APPEND
    ast.parse(proposed, filename=str(ROUTE_PATH))
    backup = ROUTE_PATH.with_name(
        ROUTE_PATH.name + ".backup-pressure-v1-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    shutil.copy2(ROUTE_PATH, backup)
    ROUTE_PATH.write_text(proposed, encoding="utf-8")
    print("Added GET /api/pressure/v1 in", ROUTE_PATH)
    print("Backup:", backup)
    print("Existing /api/snapshot handler unchanged.")


if __name__ == "__main__":
    main()

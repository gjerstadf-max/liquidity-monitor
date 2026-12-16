"""Monthly point-in-time System Liquidity calibration."""

import csv
import os
import sqlite3
import time

from collections import Counter
from pathlib import Path
from datetime import date, timedelta
from dataclasses import replace
from dotenv import dotenv_values


# =========================================================
# CONFIGURATION
# =========================================================

calibration = Path("reports/pressure_monthly_calibration.csv")

original = Path("data/liquidity.db").resolve()

pilot = Path(
    "data/liquidity_pit_pilot_20261216_090447.db"
).resolve()

research = Path("data/liquidity_pit_monthly.db").resolve()

report = Path("reports/system_liquidity_pit_monthly.csv")

if not calibration.is_file():
    raise SystemExit("Calibration CSV missing.")

if not pilot.is_file():
    raise SystemExit("Pilot database missing.")

if research in (original, pilot):
    raise SystemExit("Unsafe database path.")


# =========================================================
# LOAD FRED API KEY
# =========================================================

for path in [
    Path.cwd() / ".env",
    Path("/Users/fgjerstad/liquidity-monitor/.env"),
]:
    if os.getenv("FRED_API_KEY"):
        break

    if path.exists():
        key = dotenv_values(path).get("FRED_API_KEY")

        if key:
            os.environ["FRED_API_KEY"] = key

if not os.getenv("FRED_API_KEY"):
    raise SystemExit("FRED API key missing.")


# =========================================================
# ISOLATED RESEARCH DATABASE
# =========================================================

if not research.exists():

    source = sqlite3.connect(
        pilot.as_uri() + "?mode=ro",
        uri=True,
    )

    destination = sqlite3.connect(research)

    try:
        source.backup(destination)
    finally:
        source.close()
        destination.close()

    print("Created monthly research database.")

else:
    print("Resuming existing monthly research database.")

for protected in (original, pilot):
    if protected.exists() and os.path.samefile(
        research, protected
    ):
        raise SystemExit("Unsafe database identity.")

os.environ["INSTANCE_UNIX_SOCKET"] = ""
os.environ["DATABASE_URL"] = f"sqlite:///{research}"


# Import application modules after database selection.

from backend.database.connection import engine, get_session
from backend.catalog.series import get_series

from backend.services.provider_refresh import (
    refresh_fred_vintage_series,
)

from backend.scoring.system_liquidity_pit import (
    calculate_pit_system_liquidity,
)

from backend.metrics.system_liquidity import (
    system_liquidity_history_metrics,
)

from backend.scoring.factors import (
    score_system_liquidity,
)


if engine.url.get_backend_name() != "sqlite":
    raise SystemExit("SAFETY STOP: Not SQLite.")

if Path(engine.url.database).resolve() != research:
    raise SystemExit("SAFETY STOP: Wrong database.")

print("Database isolation: VERIFIED")
print("Research database:", research)


# =========================================================
# CALIBRATION DATES
# =========================================================

with calibration.open(newline="") as f:
    baseline_rows = list(csv.DictReader(f))

dates = [
    date.fromisoformat(row["evaluation_date"])
    for row in baseline_rows
]

assert len(dates) == 95
assert len(set(dates)) == 95

for row, assessment in zip(baseline_rows, dates):
    assert row["vintage_date"] == (
        assessment - timedelta(days=1)
    ).isoformat()

print("Assessment dates:", len(dates))
print("First:", min(dates))
print("Last:", max(dates))


# =========================================================
# SERIES DEFINITIONS
# =========================================================

rrp = replace(
    get_series("on_rrp"),
    provider="fred",
    external_id="RRPONTSYD",
    source_units="Billions of US Dollars",
    transform=None,
)

definitions = [
    get_series("reserve_balances"),
    get_series("tga"),
    rrp,
    get_series("tga_weekly_average"),
]


def vintage_count(symbol, vintage):

    with sqlite3.connect(
        research.as_uri() + "?mode=ro",
        uri=True,
    ) as conn:

        return conn.execute("""
            SELECT COUNT(v.id)
            FROM observation_vintages v
            JOIN indicators i
              ON i.id = v.indicator_id
            WHERE i.symbol = ?
              AND v.vintage_date = ?
        """, (
            symbol,
            vintage.isoformat(),
        )).fetchone()[0]


def safe_error(exc):

    return str(exc).replace(
        os.environ["FRED_API_KEY"],
        "[REDACTED]",
    )[:500]


def original_metrics(assessment, variant):

    metrics = system_liquidity_history_metrics(
        as_of_date=assessment,
        proxy_variant=variant,
    )

    score = score_system_liquidity(
        float(metrics.percentile_52_week),
        float(metrics.four_week_change_billions),
        float(metrics.thirteen_week_change_billions),
    )

    return {
        "score": float(score),
        "proxy": float(metrics.current_proxy_billions),
        "anchor": str(metrics.observation_date),
        "percentile": float(metrics.percentile_52_week),
        "change_4w": float(metrics.four_week_change_billions),
        "change_13w": float(metrics.thirteen_week_change_billions),
    }


# =========================================================
# INCREMENTAL OUTPUT
# =========================================================

results = []


def checkpoint():

    fields = list(dict.fromkeys(
        key for row in results for key in row
    ))

    temporary = report.with_suffix(".tmp")

    with temporary.open("w", newline="") as f:

        writer = csv.DictWriter(
            f,
            fieldnames=fields,
        )

        writer.writeheader()
        writer.writerows(results)

    temporary.replace(report)


# =========================================================
# MONTHLY CALIBRATION
# =========================================================

for number, (assessment, baseline) in enumerate(
    zip(dates, baseline_rows),
    start=1,
):

    vintage = assessment - timedelta(days=1)

    print(
        f"\n[{number}/{len(dates)}] "
        f"Assessment: {assessment} "
        f"Vintage: {vintage}",
        flush=True,
    )

    row = {
        "evaluation_date": str(assessment),
        "vintage_date": str(vintage),
        "event": baseline.get("event", ""),
        "original_replay_status": baseline.get(
            "replay_status", ""
        ),
        "original_coverage": baseline.get("coverage", ""),
        "original_csv_system_score": baseline.get(
            "system_liquidity_score", ""
        ),
        "original_composite": baseline.get(
            "composite_existing", ""
        ),
        "status": "pending",
    }

    errors = []

    # Retrieve exact historical vintages.

    for definition in definitions:

        symbol = definition.symbol

        existing = vintage_count(symbol, vintage)

        if existing:
            print(f"  {symbol}: reused {existing}")
            continue

        try:
            stored = refresh_fred_vintage_series(
                definition=definition,
                vintage_date=vintage,
                observation_count=(
                    400 if symbol == "on_rrp" else 60
                ),
            )

            print(
                f"  {symbol}: "
                f"inserted={stored.inserted}"
            )

        except Exception as exc:

            errors.append(
                f"{symbol}: {safe_error(exc)}"
            )

            print(
                f"  {symbol}: FAILED "
                f"{type(exc).__name__}"
            )

        finally:
            time.sleep(1.25)

    row["backfill_errors"] = " | ".join(errors)

    # Models A and C: original observation data.

    for label, variant in [
        ("A", "legacy"),
        ("C", "buffer"),
    ]:

        try:
            old = original_metrics(
                assessment,
                variant,
            )

            for name, value in old.items():
                row[f"{label}_{name}"] = value

        except Exception as exc:
            row[f"{label}_error"] = safe_error(exc)

    # Models B and D: point-in-time vintage data.

    try:

        with get_session() as session:
            pit = calculate_pit_system_liquidity(
                session,
                assessment,
            )

        row["pit_anchor"] = pit["observation_date"]
        row["pit_weeks"] = pit["observations_used"]

        for label, variant in [
            ("B", "legacy"),
            ("D", "buffer"),
        ]:

            metrics = pit[variant]

            row[f"{label}_score"] = metrics["score"]

            row[f"{label}_proxy"] = metrics[
                "current_billions"
            ]

            row[f"{label}_percentile"] = metrics[
                "percentile_52w"
            ]

            row[f"{label}_change_4w"] = metrics[
                "change_4w_billions"
            ]

            row[f"{label}_change_13w"] = metrics[
                "change_13w_billions"
            ]

        for name, value in pit["treasury_cash_flow"].items():
            row[f"cash_{name}"] = value

        row["status"] = "pit_available"

    except Exception as exc:

        row["status"] = "pit_unavailable"
        row["pit_error"] = safe_error(exc)

    # Calculate model differences.

    for name, left, right in [
        ("legacy_vintage_effect", "B", "A"),
        ("buffer_vintage_effect", "D", "C"),
        ("original_methodology_effect", "C", "A"),
        ("pit_methodology_effect", "D", "B"),
    ]:

        if (
            f"{left}_score" in row
            and f"{right}_score" in row
        ):
            row[name] = (
                row[f"{left}_score"]
                - row[f"{right}_score"]
            )

    if (
        "A_score" in row
        and row["original_csv_system_score"]
    ):
        row["original_score_reconciliation"] = (
            row["A_score"]
            - float(row["original_csv_system_score"])
        )

    if all(
        f"{label}_score" in row
        for label in ("A", "B", "C", "D")
    ):
        row["status"] = "all_four_available"

    results.append(row)
    checkpoint()

    print(
        "  Scores:",
        {
            label: round(row[f"{label}_score"], 4)
            for label in ("A", "B", "C", "D")
            if f"{label}_score" in row
        },
    )

    print("  Status:", row["status"], flush=True)


# =========================================================
# FINAL SUMMARY
# =========================================================

print("\n=== MONTHLY CALIBRATION COMPLETE ===")
print("Assessment dates:", len(results))

for status, count in Counter(
    row["status"] for row in results
).items():
    print(status, count)

print(
    "Treasury cash-flow diagnostics available:",
    sum(
        row.get("cash_available") is True
        for row in results
    ),
)

print("Report:", report)
print("Research database:", research)
print("Production changes: NONE")

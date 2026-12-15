import calendar
import csv
import os
import sqlite3
import subprocess
import sys

from datetime import date, datetime, timedelta
from pathlib import Path
from dotenv import dotenv_values

from backend.metrics.commercial_paper import get_session
from scripts.calibrate_pressure_events import run_case


YEARS = (2021, 2022, 2024, 2025)
MONTHS = (2, 5, 8)

NOVEMBER_DATES = {
    2021: date(2021, 11, 12),
    2022: date(2022, 11, 18),
    2024: date(2024, 11, 15),
    2025: date(2025, 11, 14),
}

REQUIRED = {
    "treasury_3m",
    "cp_aa_nonfinancial_30d",
    "cp_a2p2_nonfinancial_30d",
    "bank_deposits_small",
    "bank_deposits_large",
    "bank_large_time_deposits_small",
    "central_bank_liquidity_swaps",
    "fima_repo",
    "iorb",
}


def second_friday(year, month):
    weeks = calendar.monthcalendar(year, month)
    fridays = [
        week[calendar.FRIDAY]
        for week in weeks
        if week[calendar.FRIDAY] != 0
    ]
    return date(year, month, fridays[1])


dates = sorted(
    [
        second_friday(year, month)
        for year in YEARS
        for month in MONTHS
    ]
    + list(NOVEMBER_DATES.values())
)

db_path = Path("data/liquidity.db").resolve()

with get_session() as session:
    url = session.get_bind().url
    if (
        url.get_backend_name() != "sqlite"
        or Path(url.database).resolve() != db_path
    ):
        raise SystemExit("Incorrect database target")

key = dotenv_values(
    "../liquidity-monitor/.env"
).get("FRED_API_KEY")

if not key:
    raise SystemExit("Missing FRED_API_KEY")

backup = db_path.with_name(
    "liquidity.db.backup-"
    + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)

with sqlite3.connect(db_path) as src:
    with sqlite3.connect(backup) as dst:
        src.backup(dst)

print("Database verified:", db_path, flush=True)
print("Backup:", backup, flush=True)

env = os.environ.copy()
env["FRED_API_KEY"] = key
env["PYTHONPATH"] = str(Path.cwd())

output_dir = Path("reports")
log_dir = output_dir / "quarterly_backfill_logs"
log_dir.mkdir(parents=True, exist_ok=True)

rows = []

for evaluation in dates:
    vintage = (evaluation - timedelta(days=1)).isoformat()

    with sqlite3.connect(
        f"file:{db_path}?mode=ro", uri=True
    ) as db:
        available = {
            symbol
            for (symbol,) in db.execute(
                """
                SELECT DISTINCT i.symbol
                FROM observation_vintages v
                JOIN indicators i
                  ON i.id = v.indicator_id
                WHERE v.vintage_date = ?
                """,
                (vintage,),
            )
        }

    if REQUIRED.issubset(available):
        print(
            f"{evaluation}: existing vintage reused",
            flush=True,
        )
    else:
        print(
            f"{evaluation}: backfilling "
            f"{len(REQUIRED - available)} missing series",
            flush=True,
        )

        log_path = log_dir / f"{evaluation}.log"

        with log_path.open("w") as log:
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/backfill_replay_vintages.py",
                    "--date",
                    evaluation.isoformat(),
                    "--count",
                    "300",
                ],
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )

        if result.returncode:
            print(
                f"  BACKFILL FAILED — see {log_path}",
                flush=True,
            )
            rows.append({
                "event": "quarterly_pilot",
                "evaluation_date": evaluation.isoformat(),
                "scenario": "standard",
                "error": f"Backfill failed: {log_path}",
            })
            continue

    row = run_case(
        "quarterly_pilot",
        evaluation,
        "standard",
    )
    rows.append(row)

    print(
        f"  Composite: {row.get('composite_existing')} "
        f"Coverage: {row.get('coverage')}",
        flush=True,
    )

preferred = [
    "event",
    "evaluation_date",
    "scenario",
    "composite_existing",
    "composite_reserves_only",
    "coverage",
    "funding_conditions_score",
    "system_liquidity_score",
    "repo_market_pressure_score",
    "factor_count_ge_50",
    "weighted_breadth_ge_50",
    "error",
]

extra = sorted(
    set().union(*(r.keys() for r in rows))
    - set(preferred)
)

output = output_dir / "pressure_quarterly_pilot.csv"

with output.open("w", newline="") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=preferred + extra,
    )
    writer.writeheader()
    writer.writerows(rows)

print("\nQUARTERLY PILOT RESULTS")
print("=" * 100)

print(
    f"{'Date':12} {'Composite':>11} "
    f"{'Reserve-only':>13} "
    f"{'Coverage':>9} {'Breadth':>9}"
)

for row in rows:
    def fmt(key):
        v = row.get(key)
        if v is None or v == "":
            return "MISSING"
        return f"{float(v):.2f}"

    print(
        f"{row['evaluation_date']:12} "
        f"{fmt('composite_existing'):>11} "
        f"{fmt('composite_reserves_only'):>13} "
        f"{fmt('coverage'):>9} "
        f"{fmt('weighted_breadth_ge_50'):>9}"
    )

    if row.get("error"):
        print("  ERROR:", row["error"])

print("\nSaved:", output)

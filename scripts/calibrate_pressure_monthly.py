"""Resumable, read-only scoring of monthly replay dates (ALFRED backfills write to local SQLite)."""
import argparse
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

BASE = {
    "treasury_3m", "cp_aa_nonfinancial_30d", "cp_a2p2_nonfinancial_30d",
    "bank_deposits_small", "bank_deposits_large",
    "bank_large_time_deposits_small", "central_bank_liquidity_swaps",
}
OUT = Path("reports/pressure_monthly_calibration.csv")


def second_friday(year, month):
    fridays = [week[calendar.FRIDAY] for week in calendar.monthcalendar(year, month)
               if week[calendar.FRIDAY]]
    return date(year, month, fridays[1])


def month_dates(start, end):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        d = second_friday(year, month)
        if d >= start:
            yield d
        month += 1
        if month == 13:
            year, month = year + 1, 1


def required_series(vintage):
    required = set(BASE)
    required.add("ioer" if vintage < date(2021, 7, 29) else "iorb")
    if vintage >= date(2020, 4, 10):
        required.add("fima_repo")
    return required


def available_series(db_path, vintage):
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as con:
        return {symbol for (symbol,) in con.execute(
            """SELECT DISTINCT i.symbol FROM observation_vintages v
               JOIN indicators i ON i.id = v.indicator_id
               WHERE v.vintage_date = ?""", (vintage.isoformat(),))}


def read_rows():
    if not OUT.exists():
        return {}
    with OUT.open(newline="") as f:
        return {r["evaluation_date"]: r for r in csv.DictReader(f)}


def write_rows(rows):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    order = ["evaluation_date", "vintage_date", "event", "scenario",
             "composite_existing", "composite_reserves_only", "coverage",
             "factor_count_ge_50", "weighted_breadth_ge_50", "replay_status",
             "scoring_revision", "cp_freshness_policy", "error"]
    extras = sorted(set().union(*(r.keys() for r in rows.values())) - set(order))
    temp = OUT.with_suffix(".csv.tmp")
    with temp.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=order + extras)
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(rows))
    os.replace(temp, OUT)


def revision():
    result = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True)
    commit = result.stdout.strip() if result.returncode == 0 else "unknown"
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "backend/scoring", "backend/metrics"],
        capture_output=True, text=True)
    return commit + ("+uncommitted" if dirty.stdout.strip() else "")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2019-01")
    parser.add_argument("--end", default="2026-11")
    parser.add_argument("--max-new", type=int, default=6,
                        help="Maximum dates to process per invocation")
    parser.add_argument("--retry-incomplete", action="store_true")
    args = parser.parse_args()
    if args.max_new < 1:
        parser.error("--max-new must be positive")
    start = date.fromisoformat(args.start + "-01")
    end = date.fromisoformat(args.end + "-01")
    if start > end:
        parser.error("--start must not exceed --end")

    db_path = Path("data/liquidity.db").resolve()
    with get_session() as session:
        url = session.get_bind().url
        if url.get_backend_name() != "sqlite" or Path(url.database).resolve() != db_path:
            raise SystemExit("Refusing to run against any database except local SQLite")

    key = dotenv_values("../liquidity-monitor/.env").get("FRED_API_KEY")
    if not key:
        raise SystemExit("Missing FRED_API_KEY")

    backup = db_path.with_name(f"liquidity.db.backup-{datetime.now():%Y%m%d-%H%M%S-%f}")
    with sqlite3.connect(db_path) as source, sqlite3.connect(backup) as target:
        source.backup(target)
    print("Verified local DB:", db_path)
    print("Backup:", backup, flush=True)

    env = os.environ.copy()
    env["FRED_API_KEY"] = key
    env["PYTHONPATH"] = str(Path.cwd())
    logs = Path("reports/monthly_backfill_logs")
    logs.mkdir(parents=True, exist_ok=True)
    rows = read_rows()
    config_revision = revision()
    processed = 0

    for d in month_dates(start, end):
        iso = d.isoformat()
        if iso in rows and not args.retry_incomplete:
            continue
        if iso in rows and args.retry_incomplete:
            prev = rows[iso]
            if prev.get("composite_existing") not in (None, "") and float(prev.get("coverage") or 0) == 1.0:
                continue
        if processed >= args.max_new:
            break
        processed += 1
        vintage = d - timedelta(days=1)
        required = required_series(vintage)
        missing = required - available_series(db_path, vintage)
        print(f"\n{iso} | vintage {vintage} | missing {len(missing)} series", flush=True)
        row = {"event": "monthly_uniform", "evaluation_date": iso,
               "vintage_date": vintage.isoformat(), "scenario": "standard",
               "scoring_revision": config_revision,
               "cp_freshness_policy": "6_weekdays_provisional",
               "replay_status": "PIT_UNAUDITED"}

        if missing:
            log_path = logs / f"{iso}.log"
            with log_path.open("w") as log:
                result = subprocess.run(
                    [sys.executable, "scripts/backfill_replay_vintages.py",
                     "--date", iso, "--count", "300"],
                    env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
            if result.returncode:
                row["error"] = f"Backfill failure (exit {result.returncode}), see {log_path}"
            else:
                still_missing = required - available_series(db_path, vintage)
                if still_missing:
                    row["error"] = "Missing vintage series: " + ", ".join(sorted(still_missing))

        if not row.get("error"):
            try:
                row.update(run_case("monthly_uniform", d, "standard"))
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
            row["vintage_date"] = vintage.isoformat()
            row["scoring_revision"] = config_revision
            row["cp_freshness_policy"] = "6_weekdays_provisional"
            row["replay_status"] = "PIT_UNAUDITED"

        rows[iso] = row
        write_rows(rows)  # durable after every single evaluation
        print("  Score:", row.get("composite_existing"),
              "Coverage:", row.get("coverage"),
              "Error:", row.get("error", ""), flush=True)

    print("\nNewly processed:", processed)
    print("Saved:", OUT)
    complete = [r for r in rows.values()
                if r.get("composite_existing") not in (None, "")
                and float(r.get("coverage") or 0) == 1.0]
    print("Complete scored months so far:", len(complete), "/", len(rows))
    print("These are provisional replay results, not yet publication-time audited.")


if __name__ == "__main__":
    main()

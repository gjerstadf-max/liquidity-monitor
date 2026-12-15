#!/usr/bin/env python3
"""Read-only A/B/C System Liquidity historical sensitivity analysis.

Run from the liquidity-monitor worktree:
    PYTHONPATH="$PWD" ../liquidity-monitor/.venv/bin/python \
        scripts/compare_system_liquidity_variants.py

A: weekly-average reserves + latest <=Wednesday ON RRP - Wednesday TGA.
B: same reserves and ON RRP - weekly-average TGA (FRED WTREGEN).
C: weekly-average reserves alone.

Uses the project's existing system_liquidity_history_metrics() and
score_system_liquidity() functions. Does NOT edit the database or the
scoring package. Only writes a new comparison CSV in reports/.

The seven non-System-Liquidity contributions are frozen from the previously
saved monthly calibration CSV. This isolates the effect of the liquidity
measure. This is not a new publication-time/vintage-audited backtest.
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import mean
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import urlopen

from dotenv import dotenv_values

from backend.metrics.commercial_paper import get_session
from backend.metrics import system_liquidity as system_module
from backend.scoring.factors import score_system_liquidity


ROOT = Path(__file__).resolve().parents[1]
MONTHLY = ROOT / "reports" / "pressure_monthly_calibration.csv"
OUTPUT = ROOT / "reports" / "system_liquidity_variants_comparison.csv"
FACTOR_NAMES = (
    "funding_conditions",
    "repo_market_pressure",
    "treasury_intermediation",
    "treasury_market_activity",
    "commercial_paper",
    "bank_funding",
    "global_dollar_funding",
)
SYSTEM_WEIGHT = 0.15


def numeric(value):
    if value is None or str(value).strip().lower() in ("", "none", "nan", "null"):
        return None
    return float(value)


def status(value):
    if value >= 25:
        return "Stressed"
    if value >= 15:
        return "Watch"
    return "Normal"


def percentile(data, p):
    values = sorted(data)
    if not values:
        return float("nan")
    x = (len(values) - 1) * (p / 100)
    i = int(x)
    j = min(i + 1, len(values) - 1)
    return values[i] * (j - x) + values[j] * (x - i) if i != j else values[i]


def verify_local_sqlite():
    expected = (ROOT / "data" / "liquidity.db").resolve()
    with get_session() as session:
        url = session.get_bind().url
    if not url.drivername.startswith("sqlite"):
        raise RuntimeError(f"Refusing non-SQLite database {url.drivername}")
    actual = Path(url.database).resolve()
    if actual != expected:
        raise RuntimeError(f"Unexpected database: {actual} (expected {expected})")
    # Informational only: explicitly verify the DB file exists.
    with sqlite3.connect(f"file:{actual}?mode=ro", uri=True) as conn:
        check = conn.execute("SELECT COUNT(*) FROM indicators").fetchone()[0]
    print(f"Verified LOCAL SQLite: {actual} ({check} indicators)")


def fetch_weekly_tga():
    api_key = os.environ.get("FRED_API_KEY") or dotenv_values(
        str(ROOT.parent / "liquidity-monitor" / ".env")
    ).get("FRED_API_KEY")
    if not api_key:
        raise RuntimeError("FRED_API_KEY missing (original repo .env or environment)")

    params = {
        "series_id": "WTREGEN",
        "api_key": api_key,
        "file_type": "json",
        "observation_start": "2017-01-01",
        "observation_end": date.today().isoformat(),
    }
    url = "https://api.stlouisfed.org/fred/series/observations?" + urlencode(params)
    with urlopen(url, timeout=60) as response:
        raw = json.load(response)
    if "observations" not in raw:
        raise RuntimeError(f"Unexpected FRED response: {str(raw)[:300]}")
    # WTREGEN is millions of USD; underlying DB stores billions.
    tga = {
        date.fromisoformat(item["date"]): Decimal(item["value"]) / Decimal(1000)
        for item in raw["observations"]
        if item["value"] != "."
    }
    if not tga:
        raise RuntimeError("No WTREGEN values returned")
    print(f"WTREGEN fetched: {len(tga)} weekly observations; latest {max(tga)}")
    return tga


def load_variants(weekly_tga):
    original = system_module._load_system_series()
    if len(original) != 3:
        raise RuntimeError("Unexpected _load_system_series() format")
    reserves, rrp, wednesday_tga = original
    if not reserves or not rrp or not wednesday_tga:
        raise RuntimeError("Incomplete local data for System Liquidity")
    if any(reserves[i][0] < reserves[i + 1][0] for i in range(len(reserves) - 1)):
        raise RuntimeError("Reserve series is not newest-first as expected")

    relevant_reserve_dates = {d for d, _ in reserves if d >= date(2018, 1, 1)}
    absent = sorted(relevant_reserve_dates - set(weekly_tga))
    print(f"Reserve anchor dates since 2018 missing WTREGEN: {len(absent)}")
    if absent:
        print("  Sample missing:", ", ".join(map(str, absent[:12])))

    zero = Decimal(0)
    # Preserve the original dates and ordering. Missing weekly-average
    # dates are OMITTED and such evaluation windows are rejected below;
    # they are never silently substituted with Wednesday levels.
    matched_tga = [(d, weekly_tga[d]) for d, _ in wednesday_tga if d in weekly_tga]

    return {
        "A": (reserves, rrp, wednesday_tga),
        "B": (reserves, rrp, matched_tga),
        "C": (
            reserves,
            [(d, zero) for d, _ in rrp],
            [(d, zero) for d, _ in wednesday_tga],
        ),
    }, absent


@contextmanager
def use_series(data):
    # Only affects the current short-lived CLI process. No code or DB edits.
    with patch.object(system_module, "_load_system_series", return_value=data):
        yield


def calculate_system(d, variant_data):
    with use_series(variant_data):
        stats = system_module.system_liquidity_history_metrics(as_of_date=d)
    score = float(score_system_liquidity(
        float(stats.percentile_52_week),
        float(stats.four_week_change_billions),
        float(stats.thirteen_week_change_billions),
    ))
    return {
        "system_score": score,
        "system_date": stats.observation_date.isoformat(),
        "percentile_52w": float(stats.percentile_52_week),
        "change_4w_billions": float(stats.four_week_change_billions),
        "change_13w_billions": float(stats.thirteen_week_change_billions),
    }


def require_tga_coverage(source_date, reserves, tga):
    # Require exact weekly-average TGA values for the preceding up to 70
    # reserve observations, covering the 52-week percentile and trends.
    needed = [day for day, _ in reserves if day <= source_date][:70]
    if len(needed) < 14:
        raise RuntimeError("Insufficient historical reserve observations")
    missing = [day for day in needed if day not in tga]
    if missing:
        raise RuntimeError(
            f"Missing {len(missing)} matched weekly-average TGA weeks near "
            f"{source_date}: {missing[:5]}"
        )


def run_system_case(eval_date, variants, weekly_tga):
    result = {"date": eval_date.isoformat()}
    a = calculate_system(eval_date, variants["A"])
    require_tga_coverage(
        date.fromisoformat(a["system_date"]), variants["A"][0], weekly_tga
    )
    result["A"] = a
    result["B"] = calculate_system(eval_date, variants["B"])
    result["C"] = calculate_system(eval_date, variants["C"])
    for key in ("B", "C"):
        if result[key]["system_date"] != a["system_date"]:
            raise RuntimeError(
                f"Changed observation anchor under {key} on {eval_date}"
            )
    return result


def read_months():
    if not MONTHLY.exists():
        raise RuntimeError(f"Monthly calibration file not found: {MONTHLY}")
    with MONTHLY.open(newline="") as handle:
        original_rows = list(csv.DictReader(handle))

    result = []
    seen = set()
    for row in sorted(original_rows, key=lambda r: r["evaluation_date"]):
        day = date.fromisoformat(row["evaluation_date"])
        if day in seen:
            raise RuntimeError(f"Duplicate evaluation date: {day}")
        seen.add(day)
        if numeric(row.get("coverage")) != 1 or numeric(row.get("composite_existing")) is None:
            continue
        points = [numeric(row.get(name + "_points")) for name in FACTOR_NAMES]
        if any(p is None for p in points):
            raise RuntimeError(f"Missing seven-factor contribution for {day}")
        result.append((day, row, sum(points)))
    if not result:
        raise RuntimeError("No complete monthly evaluation dates")
    return result, len(original_rows)


def print_summary(rows):
    print("\n" + "=" * 86)
    print("SAME SEVEN FACTORS; THREE SYSTEM LIQUIDITY DEFINITIONS")
    print("=" * 86)
    print(f"Monthly observations compared: {len(rows)}")
    for variant, label in (
        ("A", "Current: Wednesday TGA"),
        ("B", "Matched: weekly-average TGA"),
        ("C", "Reserve-only"),
    ):
        vals = [r[f"{variant}_composite"] for r in rows]
        levels = Counter(status(x) for x in vals)
        print(f"\n{variant} — {label}")
        print(
            f"  Median {percentile(vals, 50):.2f} | "
            f"P75 {percentile(vals, 75):.2f} | "
            f"P95 {percentile(vals, 95):.2f} | "
            f"Mean {mean(vals):.2f}"
        )
        print(
            f"  Normal {levels['Normal']} | Watch {levels['Watch']} | "
            f"Stressed {levels['Stressed']}"
        )

    print("\nCLASSIFICATION CHANGES")
    print("-" * 86)
    for left, right in (("A", "B"), ("A", "C"), ("B", "C")):
        changed = [r for r in rows if r[f"{left}_status"] != r[f"{right}_status"]]
        print(f"{left} vs {right}: {len(changed)} of {len(rows)} months differ")
        for r in changed:
            print(
                f"  {r['evaluation_date']}: {left}={r[f'{left}_composite']:.2f} "
                f"({r[f'{left}_status']}) => "
                f"{right}={r[f'{right}_composite']:.2f} "
                f"({r[f'{right}_status']})"
            )

    print("\nLARGEST COMPOSITE EFFECTS — B minus A")
    print("-" * 86)
    for r in sorted(
        rows, key=lambda r: abs(r["B_composite"] - r["A_composite"]), reverse=True
    )[:12]:
        diff = r["B_composite"] - r["A_composite"]
        print(
            f"{r['evaluation_date']}: {diff:+.2f} points "
            f"(A={r['A_composite']:.2f}, B={r['B_composite']:.2f}; "
            f"system A={r['A_system_score']:.2f}, B={r['B_system_score']:.2f})"
        )


def print_events(variants, weekly_tga):
    # Events are freshly evaluated against local data (rather than using
    # old CSV contributions) and must have all eight factors available.
    from backend.scoring.service import calculate_pressure_score
    events = (
        ("Sep 2019 repo", date(2019, 9, 18)),
        ("Mar 2020", date(2020, 3, 27)),
        ("May 2022", date(2022, 5, 13)),
        ("Mar 2023", date(2023, 3, 17)),
        ("Sep 2025", date(2025, 9, 12)),
        ("Oct 2025", date(2025, 10, 31)),
        ("Dec 2026", date(2026, 12, 1)),
    )
    print("\n" + "=" * 86)
    print("EVENT CHECKS (fresh seven-factor baseline from local replay)")
    print("=" * 86)
    for label, day in events:
        try:
            report = calculate_pressure_score(as_of_date=day, strict=False)
            if report.composite.value is None or abs(report.composite.coverage - 1) > 1e-9:
                print(f"{day} {label}: incomplete coverage {report.composite.coverage:.2f}")
                continue
            system_obs = next(o for o in report.observations if o.name == "System Liquidity")
            result = run_system_case(day, variants, weekly_tga)
            if abs(result["A"]["system_score"] - float(system_obs.score)) > 1e-5:
                raise RuntimeError("Original system score did not reproduce")
            other = float(report.composite.value) - SYSTEM_WEIGHT * float(system_obs.score)
            cells = []
            for key in "ABC":
                value = other + SYSTEM_WEIGHT * result[key]["system_score"]
                cells.append(f"{key}={value:.2f} {status(value)}")
            print(f"{day} {label:15} | " + " | ".join(cells))
        except Exception as exc:
            print(f"{day} {label}: {type(exc).__name__}: {exc}")


def main():
    verify_local_sqlite()
    months, scheduled = read_months()
    print(f"Original calibration: {len(months)} complete of {scheduled} months")
    weekly_tga = fetch_weekly_tga()
    variants, absent = load_variants(weekly_tga)

    results = []
    failures = []
    for day, original, other_points in months:
        try:
            scores = run_system_case(day, variants, weekly_tga)
        except Exception as exc:
            failures.append((day, str(exc)))
            print(f"SKIP {day}: {type(exc).__name__}: {exc}")
            continue

        r = {
            "evaluation_date": day.isoformat(),
            "system_observation_date": scores["A"]["system_date"],
            "other_seven_points_frozen": other_points,
            "original_csv_composite": numeric(original["composite_existing"]),
            "original_csv_system_score": numeric(original.get("system_liquidity_score")),
        }
        for key in "ABC":
            for k, v in scores[key].items():
                if k != "system_date":
                    r[f"{key}_{k}"] = v
            composite = other_points + SYSTEM_WEIGHT * scores[key]["system_score"]
            r[f"{key}_composite"] = composite
            r[f"{key}_status"] = status(composite)
        results.append(r)

    if not results:
        raise RuntimeError("No matched monthly model results; refusing to write empty file")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print(f"\nWrote: {OUTPUT}")
    if failures:
        print(f"Omitted monthly evaluations: {len(failures)}")
        for d, reason in failures[:20]:
            print(f"  {d}: {reason}")
    print_summary(results)
    print_events(variants, weekly_tga)
    print("\nNOTE: These are sensitivity scenarios, not fully publication-time-audited replays.")
    print("No SQLite records or scoring code were changed.")


if __name__ == "__main__":
    main()

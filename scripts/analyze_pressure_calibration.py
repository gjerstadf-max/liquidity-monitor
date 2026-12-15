#!/usr/bin/env python3
"""Read-only analysis of Liquidity Monitor monthly calibration CSV.

Usage:
    python scripts/analyze_pressure_calibration.py
    python scripts/analyze_pressure_calibration.py --input reports/pressure_monthly_calibration.csv

Produces reports/pressure_historical_calibration_summary.md and
reports/pressure_annual_summary.csv. No database writes, no network calls.
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean, median, correlation

FACTOR_KEYS = (
    "funding_conditions", "system_liquidity", "repo_market_pressure",
    "treasury_intermediation", "treasury_market_activity", "commercial_paper",
    "bank_funding", "global_dollar_funding",
)


def number(value):
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("none", "nan", "null"):
        return None
    return float(s)


def fmt(value, digits=2):
    return "—" if value is None else f"{value:.{digits}f}"


def percentile(values, p):
    """Linear-interpolated empirical percentile, same convention as NumPy default."""
    data = sorted(values)
    if not data:
        return None
    location = (len(data) - 1) * p / 100
    lower = int(location)
    upper = min(lower + 1, len(data) - 1)
    fraction = location - lower
    return data[lower] * (1 - fraction) + data[upper] * fraction


def proportion(n, total):
    return "—" if total == 0 else f"{100 * n / total:.1f}%"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="reports/pressure_monthly_calibration.csv")
    parser.add_argument("--output", default="reports/pressure_historical_calibration_summary.md")
    parser.add_argument("--annual-csv", default="reports/pressure_annual_summary.csv")
    args = parser.parse_args()

    source = Path(args.input)
    if not source.is_file():
        parser.error(f"Monthly calibration file not found: {source}")

    with source.open(newline="") as handle:
        raw = list(csv.DictReader(handle))

    if not raw:
        parser.error("Monthly calibration file has no records")

    monthly = {}
    for r in raw:
        d = date.fromisoformat(r["evaluation_date"])
        month = d.strftime("%Y-%m")
        if month in monthly:
            raise SystemExit(f"Duplicate month found: {month}; resolve duplicate rows")
        monthly[month] = r

    rows = [monthly[key] for key in sorted(monthly)]
    complete = [
        r for r in rows
        if number(r.get("composite_existing")) is not None
        and number(r.get("coverage")) is not None
        and abs(number(r["coverage"]) - 1.0) < 1e-9
    ]
    incomplete = [r for r in rows if r not in complete]
    values = [number(r["composite_existing"]) for r in complete]
    reserve_pairs = [
        (r, number(r["composite_existing"]), number(r["composite_reserves_only"]))
        for r in complete
        if number(r.get("composite_reserves_only")) is not None
    ]

    output_lines = []
    def add(line=""):
        output_lines.append(line)

    add("# Liquidity Pressure Score — historical monthly calibration")
    add()
    add(f"**Dataset:** `{source}`. **Coverage:** {len(complete)} of {len(rows)} scheduled months ({proportion(len(complete), len(rows))}).")
    add()
    add("**Methodology:** One evaluation per month (second Friday), unchanged eight-factor weights; "
        "the observations with missing factor scores are excluded from distribution statistics. "
        "Historical scores are *provisional* until non-ALFRED publication timing, revisions, "
        "and source availability are audited. This table should not be read as daily peak stress.")
    add()
    add("## Overall composite distribution")
    add()
    add("| Statistic | Existing proxy | Reserve-only alternative |")
    add("|---|---:|---:|")
    reserve_values = [v for _, _, v in reserve_pairs]
    add(f"| Count | {len(values)} | {len(reserve_values)} |")
    for label, p in (("Minimum", 0), ("P25", 25), ("Median / P50", 50),
                     ("P75", 75), ("P90", 90), ("P95", 95), ("P99", 99), ("Maximum", 100)):
        add(f"| {label} | {fmt(percentile(values, p))} | {fmt(percentile(reserve_values, p))} |")
    add(f"| Mean | {fmt(mean(values) if values else None)} | {fmt(mean(reserve_values) if reserve_values else None)} |")
    add()
    add("*Percentiles use linear interpolation between ordered observations. "
        "P99 is especially unstable with fewer than 100 complete months.*")
    add()

    add("## Frequency above exploratory levels")
    add()
    add("These are diagnostic cutoffs, **not proposed Normal / Watch / Stressed boundaries**.")
    add()
    add("| Composite at or above | Months | Share of complete months |")
    add("|---|---:|---:|")
    for level in (15, 20, 25, 30, 40):
        count = sum(v >= level for v in values)
        add(f"| {level} | {count} | {proportion(count, len(values))} |")
    add()

    by_year = defaultdict(list)
    for r in complete:
        by_year[r["evaluation_date"][:4]].append(r)
    calendar_years = sorted({r["evaluation_date"][:4] for r in rows})
    add("## Year-by-year statistics")
    add()
    add("| Year | Scored / scheduled | Mean | Median | Max | Max evaluation | Months ≥20 | Months ≥30 |")
    add("|---|---:|---:|---:|---:|---|---:|---:|")
    annual_csv_rows = []
    for y in calendar_years:
        rr = by_year.get(y, [])
        vv = [number(r["composite_existing"]) for r in rr]
        scheduled = sum(r["evaluation_date"].startswith(y) for r in rows)
        highest = max(rr, key=lambda r: number(r["composite_existing"])) if rr else None
        highest_score = number(highest["composite_existing"]) if highest else None
        row = {
            "year": y,
            "scheduled_months": scheduled,
            "complete_months": len(rr),
            "mean": mean(vv) if vv else "",
            "median": median(vv) if vv else "",
            "max": highest_score if highest else "",
            "max_date": highest["evaluation_date"] if highest else "",
            "months_ge_20": sum(v >= 20 for v in vv),
            "months_ge_30": sum(v >= 30 for v in vv),
        }
        annual_csv_rows.append(row)
        add(f"| {y} | {len(rr)}/{scheduled} | {fmt(mean(vv) if vv else None)} | "
            f"{fmt(median(vv) if vv else None)} | {fmt(highest_score)} | "
            f"{row['max_date'] or '—'} | {row['months_ge_20']} | {row['months_ge_30']} |")
    add()

    add("## Ten highest-scoring monthly evaluations")
    add()
    add("| Evaluation | Composite | Reserve-only | ≥50 factors | Weighted breadth | Funding | System | Repo |")
    add("|---|---:|---:|---:|---:|---:|---:|---:|")
    for r in sorted(complete, key=lambda r: number(r["composite_existing"]), reverse=True)[:10]:
        add("| {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["evaluation_date"], fmt(number(r["composite_existing"])),
            fmt(number(r.get("composite_reserves_only"))),
            str(int(number(r["factor_count_ge_50"]))) if number(r.get("factor_count_ge_50")) is not None else "—",
            fmt(100 * number(r["weighted_breadth_ge_50"]) if number(r.get("weighted_breadth_ge_50")) is not None else None, 0) + "%" if number(r.get("weighted_breadth_ge_50")) is not None else "—",
            fmt(number(r.get("funding_conditions_score"))),
            fmt(number(r.get("system_liquidity_score"))),
            fmt(number(r.get("repo_market_pressure_score"))),
        ))
    add()

    add("## Breadth of elevated factor scores")
    add()
    add("| Factors scoring ≥50 | Months | Share of complete months |")
    add("|---|---:|---:|")
    for n in range(0, 9):
        count = sum(number(r.get("factor_count_ge_50")) == n for r in complete)
        if count:
            add(f"| {n} | {count} | {proportion(count, len(complete))} |")
    add()

    add("## Sensitivity to System Liquidity proxy")
    add()
    if reserve_pairs:
        differences = [(r, alt - original) for r, original, alt in reserve_pairs]
        biggest = max(differences, key=lambda item: abs(item[1]))
        add(f"- Mean alternative-minus-existing composite difference: **{fmt(mean(d for _, d in differences))} points**.")
        add(f"- Mean absolute difference: **{fmt(mean(abs(d) for _, d in differences))} points**.")
        add(f"- Largest absolute difference: **{fmt(biggest[1])} points** on **{biggest[0]['evaluation_date']}**.")
        if len(reserve_pairs) >= 2:
            orig = [v for _, v, _ in reserve_pairs]
            alt = [v for _, _, v in reserve_pairs]
            if len(set(orig)) > 1 and len(set(alt)) > 1:
                add(f"- Pearson correlation across matched months: **{correlation(orig, alt):.3f}**.")
    else:
        add("No matched reserve-only scores.")
    add()

    add("## Persistence at monthly sampling frequency")
    add()
    add("A run is consecutive *calendar months* with full coverage and a score at or above "
        "the indicated exploratory level. Missing months terminate a run.")
    add()
    add("| Level | Longest run | Start | End |")
    add("|---|---:|---|---|")
    for level in (15, 20, 30, 40):
        current_start = None
        current_len = 0
        longest = (0, None, None)
        prev_month_index = None
        for r in rows:
            d = date.fromisoformat(r["evaluation_date"])
            idx = d.year * 12 + d.month
            value = number(r.get("composite_existing"))
            ok = r in complete and value >= level
            if not ok:
                current_start, current_len = None, 0
            elif current_len > 0 and prev_month_index == idx - 1:
                current_len += 1
            else:
                current_start, current_len = d.strftime("%Y-%m"), 1
            if ok and current_len > longest[0]:
                longest = (current_len, current_start, d.strftime("%Y-%m"))
            prev_month_index = idx
        add(f"| {level} | {longest[0]} | {longest[1] or '—'} | {longest[2] or '—'} |")
    add()

    add("## Missing or incomplete monthly evaluations")
    add()
    if incomplete:
        for r in incomplete:
            failures = [f"{k}: {v}" for k, v in r.items() if k.endswith("_error") and v]
            add(f"- **{r['evaluation_date']}** — coverage {fmt(100 * number(r['coverage']) if number(r.get('coverage')) is not None else None, 0)}%; "
                + ("; ".join(failures) if failures else "no explicit factor error in record"))
    else:
        add("All scheduled months have full coverage.")
    add()

    add("## Interpretation and safeguards")
    add()
    add("- Monthly sampling is useful for estimating ordinary score distributions, **not** for measuring the worst day of a crisis. "
        "Use the separate historical stress-event replays to validate detection, breadth, and recovery.")
    add("- Market regimes are not balanced across time; high percentiles from this dataset describe a *sample distribution*, "
        "not the probability of a systemic crisis.")
    add("- Calendar-day and weekday freshness checks do not by themselves establish true historical publication-time availability. "
        "Non-ALFRED histories and early ON RRP observations still require a point-in-time audit.")
    add("- Inspect score composition and breadth before adopting final severity bands; do not infer broad systemic distress "
        "from a high System Liquidity percentile alone.")
    add()

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(output_lines) + "\n")

    annual = Path(args.annual_csv)
    annual.parent.mkdir(parents=True, exist_ok=True)
    with annual.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(annual_csv_rows[0]))
        writer.writeheader()
        writer.writerows(annual_csv_rows)

    print(f"Scored months: {len(complete)}/{len(rows)}")
    print(f"Median: {fmt(percentile(values, 50))}; P75: {fmt(percentile(values, 75))}; "
          f"P90: {fmt(percentile(values, 90))}; P95: {fmt(percentile(values, 95))}; "
          f"P99: {fmt(percentile(values, 99))}")
    print("\nAnnual results:")
    for y in annual_csv_rows:
        print(f"  {y['year']}  {y['complete_months']}/{y['scheduled_months']} "
              f"mean={fmt(y['mean'] if y['mean'] != '' else None)} "
              f"maximum={fmt(y['max'] if y['max'] != '' else None)}")
    print("\nFive highest monthly scores:")
    for r in sorted(complete, key=lambda r: number(r["composite_existing"]), reverse=True)[:5]:
        print(f"  {r['evaluation_date']}: {fmt(number(r['composite_existing']))} "
              f"breadth={fmt(number(r.get('weighted_breadth_ge_50')))}")
    if incomplete:
        print("\nIncomplete:", ", ".join(r["evaluation_date"] for r in incomplete))
    print("\nReport:", out)
    print("Annual CSV:", annual)


if __name__ == "__main__":
    main()

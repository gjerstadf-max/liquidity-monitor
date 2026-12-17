"""Commercial Paper source and vintage audit."""

import csv
import json
import os
import time
import sqlite3
import hashlib
import httpx

from pathlib import Path
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from collections import Counter

from dotenv import dotenv_values

from backend.scoring.factors import (
    score_commercial_paper,
)

SERIES = {
    "cp_aa_nonfinancial_30d": "RIFSPPNAAD30NB",
    "cp_a2p2_nonfinancial_30d": "RIFSPPNA2P2D30NB",
    "cp_aa_financial_30d": "RIFSPPFAAD30NB",
    "cp_financial_outstanding": "FINCP",
    "cp_nonfinancial_outstanding": "NFINCP",
}

AA = "cp_aa_nonfinancial_30d"
A2P2 = "cp_a2p2_nonfinancial_30d"

key = os.environ.get("FRED_API_KEY")

if not key:
    for path in [
        Path(".env"),
        Path.home() / "liquidity-monitor" / ".env",
    ]:
        if path.exists():
            key = dotenv_values(path).get("FRED_API_KEY")
            if key:
                break

assert key, "FRED_API_KEY not found"

DB = Path("data/liquidity.db").resolve()

conn = sqlite3.connect(
    DB.as_uri() + "?mode=ro",
    uri=True,
)

conn.execute("PRAGMA query_only = ON")

ids = dict(conn.execute("""
    SELECT symbol, id
    FROM indicators
    WHERE category = 'commercial_paper'
"""))

assert set(SERIES) <= set(ids)


def fetch(client, endpoint, **params):

    for attempt in range(4):

        time.sleep(0.65)

        try:
            response = client.get(
                f"https://api.stlouisfed.org/fred/{endpoint}",
                params={
                    "api_key": key,
                    "file_type": "json",
                    **params,
                },
            )
        except httpx.RequestError:
            if attempt == 3:
                raise RuntimeError(
                    f"FRED request failed: {endpoint}"
                ) from None
            time.sleep(2 ** attempt)
            continue

        if response.status_code == 200:
            return response.json()

        if response.status_code in (
            429, 500, 502, 503, 504
        ):
            time.sleep(2 ** (attempt + 1))
            continue

        raise RuntimeError(
            f"FRED HTTP {response.status_code}: "
            f"{endpoint}"
        )

    raise RuntimeError(f"FRED retries exhausted: {endpoint}")


def values(payload):

    rows = payload["observations"]

    assert len(rows) == int(payload["count"])

    return {
        r["date"]: (
            None if r["value"] == "."
            else Decimal(r["value"])
        )
        for r in rows
    }


def local_history(symbol):

    rows = conn.execute("""
        SELECT observation_date, value
        FROM observations
        WHERE indicator_id = ?
          AND value IS NOT NULL
        ORDER BY observation_date
    """, (ids[symbol],))

    return {
        d: Decimal(str(v))
        for d, v in rows
    }


def local_vintage(symbol, cutoff):

    rows = conn.execute("""
        SELECT observation_date, value
        FROM observation_vintages
        WHERE indicator_id = ?
          AND vintage_date = ?
          AND observation_date <= ?
          AND value IS NOT NULL
        ORDER BY observation_date
    """, (ids[symbol], cutoff, cutoff))

    return {
        d: Decimal(str(v))
        for d, v in rows
    }


def common_window(a, b):

    return sorted([
        d for d in set(a) & set(b)
        if a[d] is not None and b[d] is not None
    ], reverse=True)[:60]


def save_csv(path, rows):

    with open(path, "w", newline="") as f:

        writer = csv.DictWriter(
            f, fieldnames=list(rows[0])
        )

        writer.writeheader()
        writer.writerows(rows)

    print("Report:", path)
    print("SHA256:", hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest())


evidence = {
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "latest": {},
    "vintages": {},
}

audit = []
monthly = []

with httpx.Client(timeout=60) as client:

    print("=== LATEST SOURCE RECONCILIATION ===")

    for symbol, external_id in SERIES.items():

        local = local_history(symbol)

        metadata = fetch(
            client,
            "series",
            series_id=external_id,
        )

        payload = fetch(
            client,
            "series/observations",
            series_id=external_id,
            limit=100000,
        )

        source = values(payload)

        info = metadata["seriess"][0]

        print("\nSeries:", symbol)
        print("FRED ID:", external_id)
        print("Units:", info["units"])
        print("Frequency:", info["frequency"])
        print("Seasonal adjustment:",
              info["seasonal_adjustment"])

        evidence["latest"][symbol] = {
            "metadata": metadata,
            "payload": payload,
            "local_values": local,
        }

        first, last = min(local), max(local)
        counts = Counter()

        for d in sorted(set(local) | set(source)):

            a = local.get(d)
            b = source.get(d)

            if a is None and b is None:

                status = "source_nonnumeric_local_absent"

            elif d not in source:

                status = "source_date_absent"

            elif b is None:

                status = "local_value_source_nonnumeric"

            elif a is None:

                if d < first:
                    status = "source_older_than_local"
                elif d > last:
                    status = "source_newer_than_local"
                else:
                    status = "recoverable_local_missing"

            elif a == b:

                status = "exact_match"

            else:

                status = "value_difference"

            counts[status] += 1

            audit.append({
                "symbol": symbol,
                "external_id": external_id,
                "observation_date": d,
                "local_value": a,
                "source_value": b,
                "difference": (
                    b - a
                    if a is not None and b is not None
                    else None
                ),
                "status": status,
            })

        print("Local range:", first, last)
        print("Comparison:", dict(counts))

        for r in [
            r for r in audit
            if r["symbol"] == symbol
            and r["status"] in {
                "recoverable_local_missing",
                "local_value_source_nonnumeric",
                "source_date_absent",
                "value_difference",
            }
        ][:10]:
            print(r)

    print("\n=== ALFRED VINTAGE RECONCILIATION ===")

    with open(
        "reports/pressure_monthly_calibration.csv",
        newline="",
    ) as f:
        baseline = list(csv.DictReader(f))

    assert len(baseline) == 95

    for i, row in enumerate(baseline, start=1):

        evaluation = date.fromisoformat(
            row["evaluation_date"]
        )

        cutoff = str(
            evaluation - timedelta(days=1)
        )

        start = str(
            evaluation - timedelta(days=365)
        )

        archived = {}
        stored = {}

        evidence["vintages"][cutoff] = {}

        for symbol in (AA, A2P2):

            payload = fetch(
                client,
                "series/observations",
                series_id=SERIES[symbol],
                realtime_start=cutoff,
                realtime_end=cutoff,
                observation_start=start,
                observation_end=cutoff,
                limit=100000,
            )

            archived[symbol] = values(payload)
            stored[symbol] = local_vintage(
                symbol, cutoff
            )

            evidence["vintages"][cutoff][symbol] = {
                "payload": payload,
                "local_values": stored[symbol],
            }

        remote_dates = common_window(
            archived[AA], archived[A2P2]
        )

        local_dates = common_window(
            stored[AA], stored[A2P2]
        )

        comparable = (
            len(remote_dates) == 60
            and len(local_dates) == 60
        )

        result = {
            "evaluation_date": str(evaluation),
            "vintage_date": cutoff,
            "local_anchor": (
                local_dates[0] if local_dates else None
            ),
            "alfred_anchor": (
                remote_dates[0] if remote_dates else None
            ),
            "local_window_count": len(local_dates),
            "alfred_window_count": len(remote_dates),
            "window_dates_match": (
                comparable and remote_dates == local_dates
            ),
            "values_compared": 0,
            "value_differences": 0,
            "saved_score": row["commercial_paper_score"],
            "alfred_score": None,
            "score_difference": None,
            "intraday_vintage_verified": False,
        }

        for d in set(remote_dates) & set(local_dates):

            for symbol in (AA, A2P2):

                result["values_compared"] += 1

                if archived[symbol][d] != stored[symbol][d]:
                    result["value_differences"] += 1

        if comparable:

            d = remote_dates[0]

            spread = (
                archived[A2P2][d] - archived[AA][d]
            ) * 100

            score = score_commercial_paper(
                float(spread)
            )

            result["alfred_score"] = score

            if result["saved_score"] != "":
                result["score_difference"] = (
                    score - float(result["saved_score"])
                )

        monthly.append(result)

        if i % 10 == 0 or i == len(baseline):
            print(
                f"Completed {i}/{len(baseline)}",
                flush=True,
            )

conn.close()

print("\n=== FINAL VINTAGE RESULTS ===")

print("Assessments:", len(monthly))

print("Matching 60-observation windows:", sum(
    r["window_dates_match"] for r in monthly
))

print("Rate comparisons:", sum(
    r["values_compared"] for r in monthly
))

print("Rate differences:", sum(
    r["value_differences"] for r in monthly
))

errors = [
    abs(r["score_difference"])
    for r in monthly
    if r["score_difference"] is not None
]

print("Comparable scores:", len(errors))
print("Maximum score difference:",
      max(errors) if errors else None)

print("\n=== VINTAGE EXCEPTIONS ===")

for r in monthly:

    if (
        not r["window_dates_match"]
        or r["value_differences"]
        or r["score_difference"] is None
        or abs(r["score_difference"]) > 0.000001
    ):
        print(r)

save_csv(
    "reports/commercial_paper_source_audit.csv",
    audit,
)

save_csv(
    "reports/commercial_paper_vintage_audit.csv",
    monthly,
)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

out = Path(
    f"data/commercial_paper_evidence_{stamp}.json"
)

out.write_text(json.dumps(
    evidence,
    default=str,
    sort_keys=True,
))

print("\nEvidence:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

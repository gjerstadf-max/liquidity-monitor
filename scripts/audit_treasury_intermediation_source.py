"""Read-only reconciliation of Primary Dealer Treasury history."""

import csv
import json
import sqlite3
import hashlib

from collections import Counter
from dataclasses import asdict
from datetime import date, timedelta, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from backend.collectors.nyfed_primary_dealers import (
    fetch_primary_dealer_timeseries,
    fetch_primary_dealer_series_breaks,
    fetch_primary_dealer_series_catalog,
)

START = date(2013, 4, 3)
END = date(2026, 12, 2)

SERIES = {
    "pd_treasury_positions": ("PDPOSGST-TOT", "core"),
    "pd_treasury_transactions": ("PDGSWOEXTTOT", "core"),
    "pd_treasury_borrowed": ("PDSIOSB-UTSETTOT", "core"),
    "pd_treasury_fails_receive": ("PDFTR-USTET", "core"),
    "pd_treasury_fails_deliver": ("PDFTD-USTET", "core"),
    "pd_treasury_repo": ("PDSORA-UTSETTOT", "supporting"),
    "pd_treasury_reverse_repo": ("PDSIRRA-UTSETTOT", "supporting"),
    "pd_treasury_lent": ("PDSOOS-UTSETTOT", "research"),
}

DATES = [
    START + timedelta(weeks=i)
    for i in range((END - START).days // 7 + 1)
]

assert len(DATES) == 714

BREAKS = [
    (date(2013, 4, 3), "2013-2014"),
    (date(2015, 1, 7), "2015-2021"),
    (date(2022, 1, 5), "2022-Jun2024"),
    (date(2024, 7, 3), "Jul2024-current"),
]

def regime(day):
    return [name for start, name in BREAKS
            if start <= day][-1]

def number(value):
    if value is None:
        return None
    try:
        result = Decimal(str(value).strip())
        return result if result.is_finite() else None
    except InvalidOperation:
        return None

db = Path("data/liquidity.db").resolve()

conn = sqlite3.connect(
    db.as_uri() + "?mode=ro",
    uri=True,
)

conn.execute("PRAGMA query_only = ON")

evidence = {
    "retrieved_at": datetime.now(timezone.utc).isoformat(),
    "start": str(START),
    "end": str(END),
    "source": "New York Fed Markets API",
    "historical_vintage_verified": False,
    "series_breaks": [
        asdict(x) for x in
        fetch_primary_dealer_series_breaks()
    ],
    "catalog": [],
    "series": {},
}

catalog = fetch_primary_dealer_series_catalog()
keys = {v[0] for v in SERIES.values()}

evidence["catalog"] = [
    asdict(x) for x in catalog
    if x.key_id in keys
]

print("=== OFFICIAL REPORTING REGIMES ===")

for item in evidence["series_breaks"]:
    print(item)

print("\n=== OFFICIAL SERIES DEFINITIONS ===")

for item in evidence["catalog"]:
    print(
        item["series_break"],
        item["key_id"],
        item["description"],
    )

results = []

for symbol, (key_id, role) in SERIES.items():

    print("\nAuditing:", symbol, key_id, flush=True)

    payload = fetch_primary_dealer_timeseries(
        key_id=key_id,
        series_break=None,
    )

    evidence["series"][symbol] = {
        "key_id": key_id,
        "role": role,
        "payload": payload,
    }

    records = payload["pd"]["timeseries"]
    official = {}

    for record in records:

        day = date.fromisoformat(
            str(record["asofdate"])
        )

        if not START <= day <= END:
            continue

        if day in official:
            raise RuntimeError(
                f"Duplicate source date: {symbol} {day}"
            )

        if day.weekday() != 2:
            raise RuntimeError(
                f"Unexpected source date: {symbol} {day}"
            )

        returned_key = record.get("keyid")

        if returned_key and returned_key != key_id:
            raise RuntimeError(
                f"Unexpected key: {returned_key}"
            )

        official[day] = record.get("value")

    local = {
        date.fromisoformat(day): Decimal(str(value))
        for day, value in conn.execute("""
            SELECT o.observation_date, o.value
            FROM observations o
            JOIN indicators i
              ON i.id = o.indicator_id
            WHERE i.symbol = ?
              AND o.observation_date BETWEEN ? AND ?
        """, (symbol, str(START), str(END)))
    }

    unexpected = set(local) - set(DATES)

    if unexpected:
        raise RuntimeError(
            f"Unexpected local dates: {symbol} {unexpected}"
        )

    series_results = []

    for day in DATES:

        raw = official.get(day)
        source_value = number(raw)

        source_billions = (
            source_value / Decimal("1000")
            if source_value is not None else None
        )

        local_value = local.get(day)

        if source_billions is None:

            if local_value is not None:
                status = "local_only"
            elif day not in official:
                status = "source_date_absent"
            else:
                status = "source_nonnumeric"

        elif local_value is None:
            status = "recoverable_missing"

        elif source_billions == local_value:
            status = "exact_match"

        else:
            status = "value_difference"

        difference = (
            source_billions - local_value
            if source_billions is not None
            and local_value is not None
            else None
        )

        row = {
            "symbol": symbol,
            "key_id": key_id,
            "role": role,
            "observation_date": str(day),
            "regime": regime(day),
            "source_raw": raw,
            "source_billions": source_billions,
            "local_billions": local_value,
            "difference_billions": difference,
            "status": status,
        }

        series_results.append(row)
        results.append(row)

    print(dict(Counter(
        r["status"] for r in series_results
    )))

    for _, name in BREAKS:
        print(
            name,
            dict(Counter(
                r["status"] for r in series_results
                if r["regime"] == name
            )),
        )

conn.close()

print("\n=== TOTAL RECONCILIATION ===")
print("Comparisons:", len(results))

for role in ("core", "supporting", "research"):

    print(
        role,
        dict(Counter(
            r["status"] for r in results
            if r["role"] == role
        )),
    )

print("\n=== DISCREPANCIES ===")

for r in results:
    if r["status"] in {
        "value_difference",
        "local_only",
        "recoverable_missing",
    }:
        print(r)

report = Path(
    "reports/treasury_intermediation_source_audit.csv"
)

with report.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

path = Path(
    f"data/treasury_intermediation_evidence_{stamp}.json"
)

evidence["completed_at"] = (
    datetime.now(timezone.utc).isoformat()
)

path.write_text(
    json.dumps(evidence, sort_keys=True, indent=2)
)

print("\n=== FROZEN SOURCE EVIDENCE ===")
print("File:", path)
print("Bytes:", path.stat().st_size)
print("SHA256:", hashlib.sha256(
    path.read_bytes()
).hexdigest())

print("Report:", report)
print("Database writes: NONE")
print("Production changes: NONE")

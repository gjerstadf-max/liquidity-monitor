"""Read-only reconciliation of Treasury auction sources."""

import csv
import json
import sqlite3
import hashlib
import inspect

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from backend.collectors.treasury_fiscaldata import (
    fetch_treasury_bill_auctions_since,
)

from backend.collectors.treasury_direct import (
    fetch_treasury_direct_bill_auctions,
)

DB = Path("data/liquidity.db").resolve()

with sqlite3.connect(
    DB.as_uri() + "?mode=ro", uri=True
) as conn:

    conn.execute("PRAGMA query_only = ON")
    conn.row_factory = sqlite3.Row

    records = [
        dict(r) for r in conn.execute("""
            SELECT *
            FROM treasury_auctions
            ORDER BY auction_date, cusip
        """)
    ]

assert len(records) == 2901


def identity(r):
    return (
        str(r["cusip"]),
        str(r["auction_date"]),
    )


local = {identity(r): r for r in records}

assert len(local) == len(records)

first = min(k[1] for k in local)
last = max(k[1] for k in local)

print("=== LOCAL DATABASE ===")
print("Records:", len(local))
print("First auction:", first)
print("Last auction:", last)

print("\n=== COLLECTOR SIGNATURE ===")

signature = inspect.signature(
    fetch_treasury_bill_auctions_since
)

print(signature)

print("\n=== RETRIEVING FISCALDATA ===", flush=True)

# Use the existing historical collector.
# Fail explicitly if its interface has changed.

parameters = signature.parameters

if "start_date" in parameters:

    fiscal = fetch_treasury_bill_auctions_since(
        start_date=date.fromisoformat(first)
    )

elif "since" in parameters:

    fiscal = fetch_treasury_bill_auctions_since(
        since=date.fromisoformat(first)
    )

else:

    signature.bind(date.fromisoformat(first))

    fiscal = fetch_treasury_bill_auctions_since(
        date.fromisoformat(first)
    )

print("FiscalData returned:", len(fiscal))

assert fiscal

print("\n=== RETRIEVING TREASURYDIRECT ===", flush=True)

direct = fetch_treasury_direct_bill_auctions(
    days=120
)

print("TreasuryDirect returned:", len(direct))

assert direct

sources = {
    "FiscalData": [asdict(r) for r in fiscal],
    "TreasuryDirect": [asdict(r) for r in direct],
}

evidence = {
    "retrieved_at": datetime.now(timezone.utc).isoformat(),
    "local_first_auction": first,
    "local_last_auction": last,
    "local_records": records,
    "sources": sources,
    "historical_vintage_verified": False,
    "evidence_type": "normalized_collector_responses",
}

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

path = Path(
    f"data/treasury_auction_evidence_{stamp}.json"
)

path.write_text(
    json.dumps(
        evidence,
        default=str,
        sort_keys=True,
        indent=2,
    )
)

print("\nEvidence:", path)
print("SHA256:", hashlib.sha256(
    path.read_bytes()
).hexdigest())

fields = {
    "security_type": "structural",
    "security_term": "core",
    "cash_management_bill": "core",
    "announcement_date": "timing",
    "issue_date": "core",
    "maturity_date": "timing",
    "offering_amount_dollars": "core",
    "bid_to_cover_ratio": "core",
    "competitive_accepted_dollars": "core",
    "primary_dealer_accepted_dollars": "core",
    "total_accepted_dollars": "diagnostic",
    "soma_accepted_dollars": "diagnostic",
    "estimated_public_maturing_dollars": "research",
}


def normalize(field, value):

    if value is None:
        return None

    if field == "cash_management_bill":

        text = str(value).lower()

        if text in {"true", "1", "yes"}:
            return True

        if text in {"false", "0", "no"}:
            return False

        raise ValueError(
            f"Unexpected boolean: {value}"
        )

    if (
        field.endswith("_dollars")
        or field == "bid_to_cover_ratio"
    ):

        return Decimal(str(value))

    return str(value)


results = []

for source_name, observations in sources.items():

    indexed = {}

    for r in observations:

        key = identity(r)

        if key in indexed:
            raise RuntimeError(
                f"Duplicate source auction: "
                f"{source_name} {key}"
            )

        indexed[key] = r

    earliest = min(k[1] for k in indexed)
    latest = max(k[1] for k in indexed)

    overlap = sorted(set(local) & set(indexed))

    print("\n=== SOURCE COVERAGE:", source_name, "===")
    print("First:", earliest)
    print("Last:", latest)
    print("Matched auction records:", len(overlap))

    source_only = sorted(
        set(indexed) - set(local)
    )

    print("Source-only within historical range:", [
        k for k in source_only
        if first <= k[1] <= last
    ])

    print("Source-only after local history:", [
        k for k in source_only
        if k[1] > last
    ])

    missing = sorted(
        k for k in local
        if earliest <= k[1] <= latest
        and k not in indexed
    )

    print("Local-only within source range:", missing)

    source_results = []

    for key in overlap:

        for field, role in fields.items():

            a = normalize(
                field, local[key].get(field)
            )

            b = normalize(
                field, indexed[key].get(field)
            )

            if a is None and b is None:
                status = "both_missing"

            elif b is None:
                status = "source_missing"

            elif a is None:
                status = "recoverable_missing"

            elif a == b:
                status = "exact_match"

            else:
                status = "value_difference"

            difference = (
                b - a
                if isinstance(a, Decimal)
                and isinstance(b, Decimal)
                else None
            )

            source_results.append({
                "source": source_name,
                "cusip": key[0],
                "auction_date": key[1],
                "field": field,
                "role": role,
                "local_value": a,
                "source_value": b,
                "difference": difference,
                "status": status,
            })

    results.extend(source_results)

    for field in fields:

        print(field, dict(Counter(
            r["status"] for r in source_results
            if r["field"] == field
        )))

    print("\nCore discrepancies:")

    discrepancies = [
        r for r in source_results
        if r["role"] == "core"
        and r["status"] != "exact_match"
    ]

    for r in discrepancies[:30]:
        print(r)

    print("Total:", len(discrepancies))


print("\n=== MATURITY FIELD EXCEPTIONS ===")

groups = defaultdict(list)

for r in records:

    if r["estimated_public_maturing_dollars"] is not None:

        groups[r["issue_date"]].append(r)

for issue_date, group in sorted(groups.items()):

    values = {
        r["estimated_public_maturing_dollars"]
        for r in group
    }

    if len(values) > 1:

        print("\nIssue date:", issue_date)

        for r in group:

            print({
                k: r[k] for k in [
                    "cusip",
                    "announcement_date",
                    "auction_date",
                    "security_term",
                    "cash_management_bill",
                    "offering_amount_dollars",
                    "estimated_public_maturing_dollars",
                ]
            })

out = Path(
    "reports/treasury_auction_source_audit.csv"
)

with out.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("\n=== AUDIT COMPLETE ===")
print("Comparisons:", len(results))
print("Report:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

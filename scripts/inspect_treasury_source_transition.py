"""Investigate Treasury auction API coverage without database writes."""

import json
import hashlib
import inspect
import httpx

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from backend.collectors.treasury_direct import (
    fetch_treasury_direct_bill_auctions,
)

EVIDENCE = Path(
    "data/treasury_auction_evidence_20261217T164444Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "d561188a447d16c2a29f7435cf4d413e"
    "65642ad6f741d74559273aaa7cb68c16"
)

evidence = json.loads(EVIDENCE.read_bytes())


def identity(row):
    return (
        str(row["cusip"]),
        str(row["auction_date"])[:10],
    )


local = {
    identity(r): r
    for r in evidence["local_records"]
}

direct = {
    identity(r): r
    for r in evidence["sources"]["TreasuryDirect"]
}

fiscal = {
    identity(r): r
    for r in evidence["sources"]["FiscalData"]
}

first = min(k[1] for k in direct)
last = max(k[1] for k in direct)

expected = {
    k for k in local
    if first <= k[1] <= last
}

missing = expected - set(direct)

print("=== MISSING AUCTION CHARACTERISTICS ===")
print("Missing:", len(missing))

for name, keys in [
    ("matched", expected & set(direct)),
    ("missing", missing),
]:

    print("\nGroup:", name)

    for field in [
        "security_term",
        "reopening",
        "cash_management_bill",
    ]:

        print(field, Counter(
            local[k][field] for k in keys
        ))

print("\n=== EXISTING COLLECTOR ===")

print(inspect.getsource(
    fetch_treasury_direct_bill_auctions
))

print("\n=== COMBINED OLD SOURCE COVERAGE ===")

print("Local records absent from both:", sorted(
    set(local) - set(fiscal) - set(direct)
))

print("\n=== RAW TREASURYDIRECT RESPONSE TESTS ===")

url = (
    "https://www.treasurydirect.gov"
    "/TA_WS/securities/auctioned"
)

raw_evidence = {}


def raw_identity(row):

    auction_date = (
        row.get("competitiveAuctionCloseDate")
        or row.get("auctionDate")
    )

    if not row.get("cusip") or not auction_date:
        return None

    return (
        str(row["cusip"]),
        str(auction_date)[:10],
    )


with httpx.Client(
    timeout=60,
    follow_redirects=True,
    headers={"Accept": "application/json"},
) as client:

    for label, params in [

        ("days120", {
            "type": "Bill",
            "days": 120,
            "format": "json",
        }),

        ("days120_large_page", {
            "type": "Bill",
            "days": 120,
            "format": "json",
            "pagesize": 500,
            "pagenum": 0,
        }),

        ("days120_page1", {
            "type": "Bill",
            "days": 120,
            "format": "json",
            "pagesize": 500,
            "pagenum": 1,
        }),

    ]:

        print("\nRequest:", label)

        try:

            response = client.get(url, params=params)

            response.raise_for_status()

            payload = response.json()

            raw_evidence[label] = payload

            if not isinstance(payload, list):

                print("Unexpected response:", type(payload))
                print(str(payload)[:1000])
                continue

            print("Raw records:", len(payload))

            if payload:
                print("Raw fields:", sorted(payload[0]))

            identities = {
                k for r in payload
                if (k := raw_identity(r)) is not None
            }

            print("Identifiable records:", len(identities))

            print("Local historical matches:",
                  len(expected & identities))

            print("Previously missing recovered:",
                  len(missing & identities))

            print("Raw but not normalized:",
                  len((expected & identities) - set(direct)))

        except Exception as exc:

            print(type(exc).__name__, str(exc))

    print("\n=== UPDATED FISCALDATA ENDPOINT ===")

    new_url = (
        "https://api.fiscaldata.treasury.gov/"
        "services/api/fiscal_service/v1/accounting/od/"
        "treasury_securities_auctions_v2"
    )

    params = {
        "filter": (
            "security_type:eq:Bill,"
            "comp_auction_close_date:gte:2026-08-19"
        ),
        "sort": "comp_auction_close_date",
        "page[size]": 1000,
        "page[number]": 1,
    }

    try:

        response = client.get(
            new_url, params=params
        )

        response.raise_for_status()

        payload = response.json()

        raw_evidence["FiscalData_v2"] = payload

        rows = payload["data"]

        print("Records returned:", len(rows))
        print("Metadata:", payload.get("meta"))
        print("Pagination:", payload.get("links"))

        if rows:

            print("\nAvailable fields:")

            for field in sorted(rows[0]):
                print(field)

            print("\nFirst record:")
            print(json.dumps(rows[0], indent=2))

            print("\nLast record:")
            print(json.dumps(rows[-1], indent=2))

            keys = {
                (
                    r["cusip"],
                    r["comp_auction_close_date"],
                )
                for r in rows
            }

            print("\nUnique auction identities:", len(keys))

            print("Local historical matches:",
                  len(expected & keys))

            print("Previously missing recovered:",
                  len(missing & keys))

            print("Still missing:", sorted(missing - keys))

            print("Records beyond local history:", sorted(
                k for k in keys
                if k[1] > max(x[1] for x in local)
            ))

    except Exception as exc:

        print(type(exc).__name__, str(exc))

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

out = Path(
    f"data/treasury_source_transition_{stamp}.json"
)

out.write_text(json.dumps(
    raw_evidence,
    indent=2,
    default=str,
))

print("\nEvidence:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

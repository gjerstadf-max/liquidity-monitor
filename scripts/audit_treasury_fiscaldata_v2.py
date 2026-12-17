"""Validate FiscalData V2 auction field mappings."""

import csv
import json
import hashlib

from pathlib import Path
from collections import Counter
from decimal import Decimal

OLD = Path(
    "data/treasury_auction_evidence_20261217T164444Z.json"
)

NEW = Path(
    "data/treasury_source_transition_20261217T164936Z.json"
)

assert hashlib.sha256(OLD.read_bytes()).hexdigest() == (
    "d561188a447d16c2a29f7435cf4d413e"
    "65642ad6f741d74559273aaa7cb68c16"
)

assert hashlib.sha256(NEW.read_bytes()).hexdigest() == (
    "c50903a751216e745af2d91ca032a6f"
    "0999fb0a883362893fb59a24af965620b"
)

old = json.loads(OLD.read_bytes())
new = json.loads(NEW.read_bytes())

raw = new["FiscalData_v2"]["data"]

local = {
    (r["cusip"], r["auction_date"]): r
    for r in old["local_records"]
}

v2 = {
    (r["cusip"], r["comp_auction_close_date"]): r
    for r in raw
}

assert len(raw) == len(v2) == 115
assert len(local) == 2901

overlap = sorted(set(local) & set(v2))

assert len(overlap) == 104


def clean(value):

    if value is None:
        return None

    if str(value).strip().lower() in {
        "", "null", "none", "n/a"
    }:
        return None

    return value


def number(value):

    value = clean(value)

    if value is None:
        return None

    result = Decimal(str(value))

    if not result.is_finite():
        raise ValueError(f"Invalid number: {value}")

    return result


def boolean(value):

    value = clean(value)

    if value is None:
        return None

    value = str(value).strip().lower()

    if value in {"yes", "true", "1"}:
        return True

    if value in {"no", "false", "0"}:
        return False

    raise ValueError(f"Unexpected boolean: {value}")


def combined(inside, outside):

    # Candidate mapping only.
    # Test whether a missing outside award represents zero.

    a = number(inside)
    b = number(outside)

    if a is None:
        return None

    return a + (b if b is not None else Decimal(0))


mappings = {
    "security_type": "security_type",
    "security_term": "security_term",
    "cash_management_bill": "cash_management_bill",
    "reopening": "reopening",
    "announcement_date": "announcemt_date",
    "issue_date": "issue_date",
    "maturity_date": "maturity_date",
    "offering_amount_dollars": "offering_amt",
    "bid_to_cover_ratio": "bid_to_cover_ratio",
    "primary_dealer_accepted_dollars":
        "prim_deal_comp_par_awarded",
    "indirect_bidder_accepted_dollars":
        "indir_bid_comp_par_awarded",
    "direct_bidder_accepted_dollars":
        "dir_bid_comp_par_awarded",
    "total_accepted_dollars":
        "grand_total_par_awarded",
    "soma_accepted_dollars":
        "soma_noncomp_par_awarded",
    "estimated_public_maturing_dollars":
        "private_holdings",
    "currently_outstanding_dollars":
        "currently_outstanding",
    "high_investment_rate":
        "investment_rate",
}

CORE = {
    "security_term",
    "cash_management_bill",
    "issue_date",
    "offering_amount_dollars",
    "bid_to_cover_ratio",
    "competitive_accepted_dollars",
    "primary_dealer_accepted_dollars",
}


def normalize(field, value):

    if field in {
        "cash_management_bill",
        "reopening",
    }:
        return boolean(value)

    if (
        field.endswith("_dollars")
        or field in {
            "bid_to_cover_ratio",
            "high_investment_rate",
        }
    ):
        return number(value)

    value = clean(value)

    return str(value) if value is not None else None


results = []


def compare(key, field, candidate, source_fields):

    a = normalize(field, local[key].get(field))
    b = normalize(field, candidate)

    if a is None and b is None:
        status = "both_missing"
    elif a is None:
        status = "recoverable_missing"
    elif b is None:
        status = "source_missing"
    elif a == b:
        status = "exact_match"
    else:
        status = "value_difference"

    results.append({
        "cusip": key[0],
        "auction_date": key[1],
        "field": field,
        "role": "core" if field in CORE else "diagnostic",
        "source_fields": source_fields,
        "local_value": a,
        "v2_value": b,
        "status": status,
    })


for key in overlap:

    row = v2[key]

    for field, source_field in mappings.items():

        compare(
            key,
            field,
            row[source_field],
            source_field,
        )

    competitive = combined(
        row["subtot_comp_inside_awrd"],
        row["subtot_comp_outside_awrd"],
    )

    compare(
        key,
        "competitive_accepted_dollars",
        competitive,
        "subtot_comp_inside_awrd"
        "+subtot_comp_outside_awrd",
    )


print("=== V2 FIELD RECONCILIATION ===")
print("Matched auctions:", len(overlap))

for field in sorted({
    r["field"] for r in results
}):

    counts = Counter(
        r["status"] for r in results
        if r["field"] == field
    )

    print(field, dict(counts))


core = [
    r for r in results
    if r["role"] == "core"
]

print("\n=== CORE INPUT RESULTS ===")
print("Comparisons:", len(core))
print(dict(Counter(r["status"] for r in core)))

exceptions = [
    r for r in core
    if r["status"] != "exact_match"
]

print("\n=== CORE EXCEPTIONS ===")

for r in exceptions:
    print(r)


print("\n=== COMPETITIVE BIDDER RECONCILIATION ===")

checked = 0
failed = []

for key in overlap:

    r = v2[key]

    total = combined(
        r["subtot_comp_inside_awrd"],
        r["subtot_comp_outside_awrd"],
    )

    allocations = [
        number(r[field])
        for field in [
            "prim_deal_comp_par_awarded",
            "dir_bid_comp_par_awarded",
            "indir_bid_comp_par_awarded",
        ]
    ]

    if total is None or any(
        x is None for x in allocations
    ):
        continue

    checked += 1

    difference = sum(allocations) - total

    if difference != 0:
        failed.append((key, difference))

print("Checked:", checked)
print("Exceptions:", len(failed))

for item in failed:
    print(item)


print("\n=== SOURCE-ONLY AUCTIONS ===")

last_local = max(k[1] for k in local)

for key in sorted(set(v2) - set(local)):

    r = v2[key]

    results_available = all(
        number(r[f]) is not None
        for f in [
            "bid_to_cover_ratio",
            "prim_deal_comp_par_awarded",
            "subtot_comp_inside_awrd",
        ]
    )

    print({
        "cusip": key[0],
        "auction_date": key[1],
        "announcement_date": r["announcemt_date"],
        "issue_date": r["issue_date"],
        "security_term": r["security_term"],
        "reopening": r["reopening"],
        "offering_amount": r["offering_amt"],
        "results_fields_populated": results_available,
        "results_release": clean(
            r["pdf_filenm_comp_results"]
        ),
        "historical_gap": key[1] <= last_local,
    })


out = Path(
    "reports/treasury_fiscaldata_v2_audit.csv"
)

with out.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("\n=== AUDIT SUMMARY ===")
print("Core exceptions:", len(exceptions))
print("Report:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

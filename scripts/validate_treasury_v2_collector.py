"""Validate new collector using frozen historical evidence."""

import hashlib
import json

from pathlib import Path
from collections import Counter
from datetime import date
from decimal import Decimal

from backend.collectors.treasury_fiscaldata_v2 import (
    parse_fiscaldata_v2_bill,
)

FULL = Path(
    "data/treasury_fiscaldata_v2_full_20261217T165949Z.json"
)

OLD = Path(
    "data/treasury_auction_evidence_20261217T164444Z.json"
)

assert hashlib.sha256(FULL.read_bytes()).hexdigest() == (
    "8367d3785935fc08846bc1f6bd50c7f"
    "77826ba35d29974ea9194e6cfbcf9f535"
)

assert hashlib.sha256(OLD.read_bytes()).hexdigest() == (
    "d561188a447d16c2a29f7435cf4d413e"
    "65642ad6f741d74559273aaa7cb68c16"
)

full = json.loads(FULL.read_bytes())
old = json.loads(OLD.read_bytes())

raw = [
    row
    for page in full["pages"]
    for row in page["data"]
]

bills = [
    parse_fiscaldata_v2_bill(row)
    for row in raw
]

assert len(bills) == 2912

index = {
    bill.identity: bill
    for bill in bills
}

assert len(index) == len(bills)

print("=== COLLECTOR VALIDATION ===")
print("Parsed:", len(bills))

print(Counter(
    "results_populated"
    if b.results_populated
    else "results_incomplete"
    for b in bills
))

fields = [
    "security_term",
    "cash_management_bill",
    "issue_date",
    "offering_amount_dollars",
    "bid_to_cover_ratio",
    "competitive_accepted_dollars",
    "primary_dealer_accepted_dollars",
]

errors = []
compared = 0

for row in old["local_records"]:

    key = (
        row["cusip"],
        date.fromisoformat(row["auction_date"]),
    )

    bill = index[key]

    for field in fields:

        stored = row[field]
        collected = getattr(bill, field)

        if isinstance(collected, Decimal):
            stored = Decimal(str(stored))

        elif isinstance(collected, date):
            stored = date.fromisoformat(stored)

        elif isinstance(collected, bool):
            assert stored in (0, 1, True, False)
            stored = bool(stored)

        compared += 1

        if stored != collected:

            errors.append((
                key, field, stored, collected
            ))

print("\n=== HISTORICAL RECONCILIATION ===")
print("Comparisons:", compared)
print("Errors:", len(errors))

for item in errors[:20]:
    print(item)

assert compared == 20307
assert not errors

print("\n=== ANNOUNCED / INCOMPLETE AUCTIONS ===")

for bill in bills:

    if not bill.results_populated:

        print(
            bill.identity,
            bill.security_term,
            "settlement=", bill.issue_date,
            "offering=", bill.offering_amount_dollars,
            "results_release=", bill.results_release,
        )

print("\nDatabase writes: NONE")
print("Production changes: NONE")

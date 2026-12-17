"""Full historical FiscalData V2 reconciliation. No database writes."""

import csv
import json
import hashlib
import httpx

from pathlib import Path
from decimal import Decimal
from collections import Counter, defaultdict
from datetime import datetime, timezone

EVIDENCE = Path(
    "data/treasury_auction_evidence_20261217T164444Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "d561188a447d16c2a29f7435cf4d413e"
    "65642ad6f741d74559273aaa7cb68c16"
)

old = json.loads(EVIDENCE.read_bytes())

local = {
    (r["cusip"], r["auction_date"]): r
    for r in old["local_records"]
}

assert len(local) == 2901

first = min(k[1] for k in local)
last = max(k[1] for k in local)

URL = (
    "https://api.fiscaldata.treasury.gov/"
    "services/api/fiscal_service/v1/accounting/od/"
    "treasury_securities_auctions_v2"
)

FIELDS = [
    "record_date",
    "cusip",
    "security_type",
    "security_term",
    "cash_management_bill",
    "reopening",
    "announcemt_date",
    "comp_auction_close_date",
    "comp_auction_close_time",
    "issue_date",
    "maturity_date",
    "offering_amt",
    "bid_to_cover_ratio",
    "subtot_comp_inside_awrd",
    "subtot_comp_outside_awrd",
    "prim_deal_comp_par_awarded",
    "dir_bid_comp_par_awarded",
    "indir_bid_comp_par_awarded",
    "soma_noncomp_par_awarded",
    "private_holdings",
    "grand_total_par_awarded",
    "total_par_inside_awarded",
    "total_par_outside_awarded",
    "pdf_filenm_comp_results",
    "pdf_filenm_announcemt",
    "xml_filenm_comp_results",
    "xml_filenm_announcemt",
]

print("=== RETRIEVING FULL V2 HISTORY ===")

pages = []
rows = []
page = 1
expected_total = None

with httpx.Client(timeout=90) as client:

    while True:

        response = client.get(
            URL,
            params={
                "filter": (
                    "security_type:eq:Bill,"
                    f"comp_auction_close_date:gte:{first}"
                ),
                "fields": ",".join(FIELDS),
                "sort": "comp_auction_close_date,cusip",
                "page[size]": 1000,
                "page[number]": page,
            },
        )

        response.raise_for_status()
        payload = response.json()

        meta = payload["meta"]
        total = int(meta["total-count"])
        total_pages = int(meta["total-pages"])

        if expected_total is None:
            expected_total = total

        assert total == expected_total, (
            "Source count changed during retrieval"
        )

        batch = payload["data"]

        assert len(batch) == int(meta["count"])

        pages.append(payload)
        rows.extend(batch)

        print(
            f"Page {page}/{total_pages}: "
            f"{len(batch)} records",
            flush=True,
        )

        if page >= total_pages:
            break

        assert batch, "Unexpected empty page"

        page += 1

assert len(rows) == expected_total

v2 = {}

for r in rows:

    key = (
        r["cusip"],
        r["comp_auction_close_date"],
    )

    if key in v2:
        raise RuntimeError(
            f"Duplicate auction identity: {key}"
        )

    v2[key] = r

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

path = Path(
    f"data/treasury_fiscaldata_v2_full_{stamp}.json"
)

path.write_text(json.dumps({
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "source": URL,
    "selected_fields": FIELDS,
    "pages": pages,
    "historical_vintage_verified": False,
}, indent=2))

print("\nEvidence:", path)
print("SHA256:", hashlib.sha256(
    path.read_bytes()
).hexdigest())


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

    assert result.is_finite()

    return result


def boolean(value):

    value = clean(value)

    if value is None:
        return None

    text = str(value).lower()

    if text in {"yes", "true", "1"}:
        return True

    if text in {"no", "false", "0"}:
        return False

    raise ValueError(value)


def competitive(row):

    a = number(row["subtot_comp_inside_awrd"])
    b = number(row["subtot_comp_outside_awrd"])

    if a is None:
        return None

    return a + (
        b if b is not None else Decimal(0)
    )


def normalize(field, value):

    if field == "cash_management_bill":
        return boolean(value)

    if field.endswith("_dollars") or (
        field == "bid_to_cover_ratio"
    ):
        return number(value)

    return clean(value)


def core_fields(row):

    return {
        "security_term": row["security_term"],
        "cash_management_bill":
            row["cash_management_bill"],
        "issue_date": row["issue_date"],
        "offering_amount_dollars":
            row["offering_amt"],
        "bid_to_cover_ratio":
            row["bid_to_cover_ratio"],
        "competitive_accepted_dollars":
            competitive(row),
        "primary_dealer_accepted_dollars":
            row["prim_deal_comp_par_awarded"],
    }


overlap = sorted(set(local) & set(v2))

missing = sorted(set(local) - set(v2))

historical_gaps = sorted(
    k for k in set(v2) - set(local)
    if k[1] <= last
)

new_auctions = sorted(
    k for k in set(v2) - set(local)
    if k[1] > last
)

print("\n=== FULL HISTORICAL COVERAGE ===")
print("Local auctions:", len(local))
print("V2 auctions:", len(v2))
print("Matched:", len(overlap))
print("Local records missing from V2:", len(missing))
print("Historical gaps in local:", len(historical_gaps))
print("Records after baseline:", len(new_auctions))

print("\nMissing local records:", missing)

results = []

for key in overlap:

    for field, candidate in core_fields(v2[key]).items():

        a = normalize(field, local[key][field])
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
            "local_value": a,
            "v2_value": b,
            "status": status,
        })

print("\n=== CORE FIELD RECONCILIATION ===")

for field in core_fields(rows[0]):

    print(field, dict(Counter(
        r["status"] for r in results
        if r["field"] == field
    )))

print("\nTotal:", len(results))
print(dict(Counter(
    r["status"] for r in results
)))

exceptions = [
    r for r in results
    if r["status"] != "exact_match"
]

print("\nFirst 30 core exceptions:")

for r in exceptions[:30]:
    print(r)


print("\n=== COMPETITIVE BIDDER VALIDATION ===")

checked = 0
unavailable = 0
failed = []

for key, row in v2.items():

    allocations = [
        number(row[f])
        for f in [
            "prim_deal_comp_par_awarded",
            "dir_bid_comp_par_awarded",
            "indir_bid_comp_par_awarded",
        ]
    ]

    total = competitive(row)

    if total is None or any(
        a is None for a in allocations
    ):
        unavailable += 1
        continue

    checked += 1

    difference = sum(allocations) - total

    if difference != 0:
        failed.append((key, difference))

print("Checked:", checked)
print("Unavailable:", unavailable)
print("Failed:", len(failed))

for item in failed[:30]:
    print(item)


print("\n=== HISTORICAL AUCTIONS TO INVESTIGATE ===")

for key in historical_gaps:

    row = v2[key]

    print({
        "identity": key,
        "term": row["security_term"],
        "cmb": row["cash_management_bill"],
        "issue_date": row["issue_date"],
        "offering": row["offering_amt"],
        "results_release": clean(
            row["pdf_filenm_comp_results"]
        ),
    })


print("\n=== NEW AUCTIONS AND ANNOUNCEMENTS ===")

for key in new_auctions:

    row = v2[key]

    print({
        "identity": key,
        "announcement": row["announcemt_date"],
        "issue_date": row["issue_date"],
        "term": row["security_term"],
        "offering": row["offering_amt"],
        "results_release": clean(
            row["pdf_filenm_comp_results"]
        ),
    })


out = Path(
    "reports/treasury_fiscaldata_v2_full_audit.csv"
)

with out.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("\n=== FINAL AUDIT SUMMARY ===")
print("Core comparisons:", len(results))
print("Core exceptions:", len(exceptions))
print("Missing local records:", len(missing))
print("Historical gaps:", len(historical_gaps))
print("Bidder reconciliation failures:", len(failed))

print("Report:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")

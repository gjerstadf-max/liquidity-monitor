"""FiscalData V2 Treasury bill collector.

Read-only collection. Not connected to production refresh.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx


URL = (
    "https://api.fiscaldata.treasury.gov/"
    "services/api/fiscal_service/v1/accounting/od/"
    "treasury_securities_auctions_v2"
)

FIELDS = (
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
    "pdf_filenm_comp_results",
    "pdf_filenm_announcemt",
    "xml_filenm_comp_results",
    "xml_filenm_announcemt",
    "private_holdings",
    "grand_total_par_awarded",
)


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

    value = str(value).strip().lower()

    if value in {"yes", "true", "1"}:
        return True

    if value in {"no", "false", "0"}:
        return False

    raise ValueError(f"Invalid boolean: {value}")


@dataclass(frozen=True)
class FiscalDataV2Bill:

    cusip: str
    auction_date: date
    announcement_date: date
    issue_date: date
    maturity_date: date

    security_term: str
    cash_management_bill: bool
    reopening: bool

    offering_amount_dollars: Decimal

    bid_to_cover_ratio: Decimal | None
    competitive_accepted_dollars: Decimal | None
    primary_dealer_accepted_dollars: Decimal | None
    direct_bidder_accepted_dollars: Decimal | None
    indirect_bidder_accepted_dollars: Decimal | None

    results_release: str | None
    announcement_release: str | None
    results_populated: bool

    @property
    def identity(self):
        return self.cusip, self.auction_date


def parse_fiscaldata_v2_bill(row):

    if row["security_type"] != "Bill":
        raise ValueError("Expected Treasury bill")

    cusip = str(row["cusip"])

    if len(cusip) != 9:
        raise ValueError(f"Invalid CUSIP: {cusip}")

    announcement = date.fromisoformat(
        row["announcemt_date"]
    )

    auction = date.fromisoformat(
        row["comp_auction_close_date"]
    )

    issue = date.fromisoformat(row["issue_date"])
    maturity = date.fromisoformat(row["maturity_date"])

    if not announcement <= auction <= issue < maturity:
        raise ValueError(
            f"Invalid date sequence: {cusip} {auction}"
        )

    offering = number(row["offering_amt"])

    if offering is None or offering <= 0:
        raise ValueError("Missing or invalid offering amount")

    inside = number(row["subtot_comp_inside_awrd"])
    outside = number(row["subtot_comp_outside_awrd"])

    competitive = (
        inside + (outside if outside is not None else 0)
        if inside is not None else None
    )

    dealer = number(row["prim_deal_comp_par_awarded"])
    direct = number(row["dir_bid_comp_par_awarded"])
    indirect = number(row["indir_bid_comp_par_awarded"])
    btc = number(row["bid_to_cover_ratio"])

    values = [
        competitive, dealer, direct, indirect, btc
    ]

    populated = all(v is not None for v in values)

    if populated:

        if competitive <= 0 or btc <= 0:
            raise ValueError("Invalid competitive auction results")

        if min(dealer, direct, indirect) < 0:
            raise ValueError("Negative bidder allocation")

        if dealer + direct + indirect != competitive:
            raise ValueError(
                f"Bidder reconciliation failed: "
                f"{cusip} {auction}"
            )

    term = clean(row["security_term"])

    if term is None:
        raise ValueError("Missing security term")

    return FiscalDataV2Bill(
        cusip=cusip,
        auction_date=auction,
        announcement_date=announcement,
        issue_date=issue,
        maturity_date=maturity,
        security_term=str(term),
        cash_management_bill=boolean(
            row["cash_management_bill"]
        ),
        reopening=boolean(row["reopening"]),
        offering_amount_dollars=offering,
        bid_to_cover_ratio=btc,
        competitive_accepted_dollars=competitive,
        primary_dealer_accepted_dollars=dealer,
        direct_bidder_accepted_dollars=direct,
        indirect_bidder_accepted_dollars=indirect,
        results_release=clean(
            row["pdf_filenm_comp_results"]
        ),
        announcement_release=clean(
            row["pdf_filenm_announcemt"]
        ),
        results_populated=populated,
    )


def fetch_fiscaldata_v2_bill_rows(
    start_date: date,
    client: httpx.Client,
):

    rows = []
    expected_total = None
    expected_pages = None
    page = 1

    while True:

        response = client.get(
            URL,
            params={
                "filter": (
                    "security_type:eq:Bill,"
                    f"comp_auction_close_date:gte:{start_date}"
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
        pages = int(meta["total-pages"])
        batch = payload["data"]

        if expected_total is None:
            expected_total = total
            expected_pages = pages

        if (
            total != expected_total
            or pages != expected_pages
        ):
            raise RuntimeError(
                "Source pagination changed during retrieval"
            )

        if len(batch) != int(meta["count"]):
            raise RuntimeError("Page count mismatch")

        if not batch:
            raise RuntimeError("Empty auction response page")

        rows.extend(batch)

        if page >= expected_pages:
            break

        page += 1

    if len(rows) != expected_total:
        raise RuntimeError("Incomplete auction retrieval")

    seen = set()

    for row in rows:

        bill = parse_fiscaldata_v2_bill(row)

        if bill.auction_date < start_date:
            raise RuntimeError("Unexpected auction date")

        if bill.identity in seen:
            raise RuntimeError(
                f"Duplicate auction: {bill.identity}"
            )

        seen.add(bill.identity)

    return rows

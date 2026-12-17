from datetime import date
from decimal import Decimal

import httpx
import pytest

from backend.collectors.treasury_fiscaldata_v2 import (
    parse_fiscaldata_v2_bill,
    fetch_fiscaldata_v2_bill_rows,
)


def sample():

    return {
        "cusip": "912797WG8",
        "security_type": "Bill",
        "security_term": "17-Week",
        "cash_management_bill": "No",
        "reopening": "No",
        "announcemt_date": "2026-08-18",
        "comp_auction_close_date": "2026-08-19",
        "issue_date": "2026-08-25",
        "maturity_date": "2026-12-22",
        "offering_amt": "72000000000",
        "bid_to_cover_ratio": "3.35",
        "subtot_comp_inside_awrd": "71122721400",
        "subtot_comp_outside_awrd": "null",
        "prim_deal_comp_par_awarded": "23393700000",
        "dir_bid_comp_par_awarded": "4496357000",
        "indir_bid_comp_par_awarded": "43232664400",
        "pdf_filenm_comp_results": "R_20260819_1.pdf",
        "pdf_filenm_announcemt": "A_20260818_2.pdf",
    }


def test_completed_auction():

    bill = parse_fiscaldata_v2_bill(sample())

    assert bill.results_populated
    assert bill.security_term == "17-Week"

    assert bill.competitive_accepted_dollars == (
        Decimal("71122721400")
    )


def test_announced_auction_preserves_missing_results():

    row = sample()

    row["security_term"] = "119-Day"

    for field in [
        "bid_to_cover_ratio",
        "subtot_comp_inside_awrd",
        "subtot_comp_outside_awrd",
        "prim_deal_comp_par_awarded",
        "dir_bid_comp_par_awarded",
        "indir_bid_comp_par_awarded",
        "pdf_filenm_comp_results",
    ]:
        row[field] = "null"

    bill = parse_fiscaldata_v2_bill(row)

    assert not bill.results_populated
    assert bill.competitive_accepted_dollars is None
    assert bill.security_term == "119-Day"


def test_outside_competitive_award():

    row = sample()

    row["subtot_comp_outside_awrd"] = "1000000"
    row["prim_deal_comp_par_awarded"] = "23394700000"

    bill = parse_fiscaldata_v2_bill(row)

    assert bill.competitive_accepted_dollars == (
        Decimal("71123721400")
    )


def test_bidder_mismatch_fails():

    row = sample()

    row["prim_deal_comp_par_awarded"] = "1"

    with pytest.raises(ValueError, match="reconciliation"):
        parse_fiscaldata_v2_bill(row)


def test_invalid_dates_fail():

    row = sample()
    row["issue_date"] = "2026-08-17"

    with pytest.raises(ValueError, match="date sequence"):
        parse_fiscaldata_v2_bill(row)


def test_duplicate_identity_fails():

    def handler(request):

        return httpx.Response(
            200,
            json={
                "meta": {
                    "count": 2,
                    "total-count": 2,
                    "total-pages": 1,
                },
                "data": [sample(), sample()],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(handler)
    ) as client:

        with pytest.raises(RuntimeError, match="Duplicate"):
            fetch_fiscaldata_v2_bill_rows(
                date(2026, 8, 1),
                client,
            )


def test_incomplete_pagination_fails():

    def handler(request):

        return httpx.Response(
            200,
            json={
                "meta": {
                    "count": 1,
                    "total-count": 2,
                    "total-pages": 1,
                },
                "data": [sample()],
            },
        )

    with httpx.Client(
        transport=httpx.MockTransport(handler)
    ) as client:

        with pytest.raises(RuntimeError, match="Incomplete"):
            fetch_fiscaldata_v2_bill_rows(
                date(2026, 8, 1),
                client,
            )

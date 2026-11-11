"""Recent U.S. Treasury bill auctions from TreasuryDirect.

Read-only collector.  Does not write to the database, change signal
thresholds, or alter the existing FiscalData historical collector.

The mapping deliberately uses the same TreasuryAuction model as the
existing FiscalData collector, with dollar amounts in *source dollars*.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import httpx

from backend.collectors.treasury_fiscaldata import TreasuryAuction


TREASURY_DIRECT_AUCTIONED_URL = (
    "https://www.treasurydirect.gov/TA_WS/securities/auctioned"
)


def _date(value: object) -> date | None:
    if value is None or str(value).strip().lower() in ("", "null", "none"):
        return None
    return date.fromisoformat(str(value)[:10])


def _money(value: object) -> Decimal | None:
    if value is None:
        return None
    cleaned = str(value).strip().replace(",", "").replace("$", "")
    if cleaned.lower() in ("", "null", "none"):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid TreasuryDirect numeric value: {value!r}") from exc


def _yes_no(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if cleaned in ("yes", "y", "true", "1"):
        return True
    if cleaned in ("no", "n", "false", "0"):
        return False
    if cleaned in ("", "null", "none"):
        return None
    raise ValueError(f"Unexpected TreasuryDirect boolean: {value!r}")


def parse_treasury_direct_bill(row: dict) -> TreasuryAuction:
    """Convert one TreasuryDirect /auctioned Bill row to existing model."""
    if row.get("securityType", row.get("type")) != "Bill":
        raise ValueError("Expected TreasuryDirect Bill security")

    auction_date = _date(row.get("competitiveAuctionCloseDate"))
    issue_date = _date(row.get("issueDate"))
    maturity_date = _date(row.get("maturityDate"))
    if not (auction_date and issue_date and maturity_date):
        raise ValueError(
            "TreasuryDirect row lacks auction/issue/maturity dates: "
            f"{row.get('cusip')!r}"
        )

    # TreasuryDirect's auction date is competitiveAuctionCloseDate,
    # NOT an 'auctionDate' field (which is absent from observed rows).
    return TreasuryAuction(
        record_date=_date(row.get("updatedTimestamp")) or auction_date,
        cusip=str(row.get("cusip") or ""),
        security_type="Bill",
        security_term=str(row.get("securityTerm") or ""),
        announcement_date=_date(row.get("announcementDate")),
        auction_date=auction_date,
        issue_date=issue_date,
        maturity_date=maturity_date,
        reopening=_yes_no(row.get("reopening")),
        cash_management_bill=_yes_no(row.get("cashManagementBill")),
        offering_amount_dollars=_money(row.get("offeringAmount")),
        competitive_tendered_dollars=_money(
            row.get("subtotalCompetitiveParRecognizedInsideOfOfferingAmount")
        ),
        competitive_accepted_dollars=_money(
            row.get("subtotalCompetitiveParAwardedInsideOfOfferingAmount")
        ),
        noncompetitive_accepted_dollars=_money(
            row.get("subtotalNoncompetitiveParAwardedInsideOfOfferingAmount")
        ),
        fima_tendered_dollars=_money(
            row.get("fimaNoncompetitiveParRecognized")
        ),
        fima_accepted_dollars=_money(
            row.get("fimaNoncompetitiveParAwarded")
        ),
        soma_tendered_dollars=_money(
            row.get("somaNoncompetitiveParRecognized")
        ),
        soma_accepted_dollars=_money(
            row.get("somaNoncompetitiveParAwarded")
        ),
        total_tendered_dollars=_money(
            row.get("totalParRecognizedInsideOfOfferingAmount")
        ),
        total_accepted_dollars=_money(
            row.get("totalParAwardedInsideOfOfferingAmount")
        ),
        primary_dealer_tendered_dollars=_money(
            row.get("primaryDealersCompetitiveParRecognized")
        ),
        primary_dealer_accepted_dollars=_money(
            row.get("primaryDealersCompetitiveParAwarded")
        ),
        indirect_bidder_tendered_dollars=_money(
            row.get("indirectBiddersCompetitiveParRecognized")
        ),
        indirect_bidder_accepted_dollars=_money(
            row.get("indirectBiddersCompetitiveParAwarded")
        ),
        direct_bidder_tendered_dollars=_money(
            row.get("directBiddersCompetitiveParRecognized")
        ),
        direct_bidder_accepted_dollars=_money(
            row.get("directBiddersCompetitiveParAwarded")
        ),
        treasury_retail_accepted_dollars=_money(
            row.get("retailNoncompetitiveParAwarded")
        ),
        bid_to_cover_ratio=_money(row.get("bidToCoverRatio")),
        high_investment_rate=_money(row.get("investmentRate")),
        currently_outstanding_dollars=_money(row.get("currentlyOutstanding")),
        estimated_public_maturing_dollars=None,
    )


def fetch_treasury_direct_bill_auctions(days: int = 120) -> list[TreasuryAuction]:
    """Fetch recent *completed* bill auctions. Never writes to storage.

    TreasuryDirect supports a `days` parameter.  We also apply an
    independent local cutoff so endpoint parameter changes are visible.
    """
    if days < 28:
        raise ValueError("days must be at least 28")

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        response = client.get(
            TREASURY_DIRECT_AUCTIONED_URL,
            params={"format": "json", "days": days},
        )
        response.raise_for_status()
        payload = response.json()

    if not isinstance(payload, list):
        raise RuntimeError("Unexpected TreasuryDirect response type")

    earliest = date.today() - timedelta(days=days)
    auctions: list[TreasuryAuction] = []
    seen: set[tuple[str, date]] = set()

    for row in payload:
        if row.get("securityType", row.get("type")) != "Bill":
            continue
        auction = parse_treasury_direct_bill(row)
        if not (earliest <= auction.auction_date <= date.today()):
            continue
        key = (auction.cusip, auction.auction_date)
        if key in seen:
            continue
        seen.add(key)
        auctions.append(auction)

    if not auctions:
        raise RuntimeError("TreasuryDirect returned no recent bill auctions")
    auctions.sort(key=lambda x: (x.auction_date, x.cusip))
    return auctions

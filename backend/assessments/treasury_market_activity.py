from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from backend.database.connection import get_session
from backend.database.models import TreasuryAuctionRecord
from backend.metrics.treasury_market_activity import REGULAR_BILL_TERMS


from backend.assessments.models import (
    Assessment,
)

from backend.signals.treasury_market_activity import (
    evaluate_treasury_market_activity_signal,
)


# =============================================================
# SIGNAL -> ASSESSMENT
# =============================================================


SEVERITY_VERDICT = {
    "Normal": "Normal",
    "Watch": "Watch",
    "Warning": "Elevated",
    "Critical": "Stressed",
}


SEVERITY_CONFIDENCE = {
    "Normal": "High",
    "Watch": "Moderate",
    "Warning": "High",
    "Critical": "High",
}


# =============================================================
# PUBLIC ASSESSMENT
# =============================================================


def _treasury_data_unavailable(
    as_of_date: date | None,
) -> Assessment | None:
    """Check the exact eligible auction population before severity scoring.

    For replay, retain the Treasury metric's as_of_date - 1 cutoff.
    Operational thresholds are initial safeguards, not market stress levels.
    """
    cutoff = (
        as_of_date - timedelta(days=1)
        if as_of_date is not None
        else datetime.now(ZoneInfo("America/New_York")).date()
    )
    start = cutoff - timedelta(days=27)

    with get_session() as session:
        dates = session.scalars(
            select(TreasuryAuctionRecord.auction_date)
            .where(TreasuryAuctionRecord.auction_date >= start)
            .where(TreasuryAuctionRecord.auction_date <= cutoff)
            .where(TreasuryAuctionRecord.security_term.in_(REGULAR_BILL_TERMS))
            .where(TreasuryAuctionRecord.cash_management_bill.is_(False))
            .where(TreasuryAuctionRecord.bid_to_cover_ratio.is_not(None))
            .where(TreasuryAuctionRecord.competitive_accepted_dollars.is_not(None))
            .where(TreasuryAuctionRecord.competitive_accepted_dollars > 0)
            .where(TreasuryAuctionRecord.primary_dealer_accepted_dollars.is_not(None))
            .where(TreasuryAuctionRecord.offering_amount_dollars.is_not(None))
            .where(TreasuryAuctionRecord.offering_amount_dollars > 0)
        ).all()

    latest = max(dates, default=None)
    age_days = (cutoff - latest).days if latest is not None else None
    if len(dates) >= 12 and age_days is not None and age_days <= 7:
        return None

    return Assessment(
        category="Treasury Market Activity",
        verdict="Unavailable",
        confidence="Low",
        observation_date=latest,
        summary=(
            "Treasury auction data are too sparse or stale to assess: "
            f"{len(dates)} scorable auctions in the 28-day period "
            f"ending {cutoff}; latest scorable auction: {latest}. "
            "Requires at least 12 and a latest auction no more than "
            "7 calendar days old. No economic stress verdict was assigned."
        ),
    )


def assess_treasury_market_activity(
    as_of_date: date | None = None,
) -> Assessment:
    """
    Convert the Treasury Market Activity signal into
    a qualitative assessment.

    Factor #5 evaluates Treasury bill supply load and
    auction absorption as separate dimensions.

    Heavy supply alone can warrant monitoring, while
    weak auction absorption or convergence across both
    dimensions can produce a more severe assessment.
    """

    unavailable = _treasury_data_unavailable(as_of_date)
    if unavailable is not None:
        return unavailable

    signal = (
        evaluate_treasury_market_activity_signal(
            as_of_date=as_of_date
        )
    )

    return Assessment(
        category=
            "Treasury Market Activity",

        verdict=
            SEVERITY_VERDICT[
                signal.severity
            ],

        confidence=
            SEVERITY_CONFIDENCE[
                signal.severity
            ],

        summary=
            signal.message,
        observation_date=
            signal.observation_date,
    )

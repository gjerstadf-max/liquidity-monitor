"""Research-only publication-adjusted Funding Conditions."""

from statistics import mean, pstdev
from decimal import Decimal

from backend.scoring.factors import score_funding

from backend.services.reference_rate_calendar import (
    CALENDAR_VERSION,
    expected_common_dates,
    reference_rate_publication,
)


def calculate_funding_reconstruction(
    sofr,
    effr,
    assessment_time,
):

    dates = expected_common_dates(
        assessment_time,
        count=60,
    )

    missing = [
        (symbol, day)
        for symbol, series in (
            ("sofr", sofr),
            ("effr", effr),
        )
        for day in dates
        if day not in series
    ]

    if missing:
        raise RuntimeError(
            f"Missing expected funding observations: "
            f"{missing[:10]}"
        )

    spreads = [
        float(
            (
                Decimal(str(sofr[day]))
                - Decimal(str(effr[day]))
            ) * Decimal("100")
        )
        for day in dates
    ]

    average = mean(spreads)
    volatility = pstdev(spreads)

    zscore = (
        (spreads[0] - average) / volatility
        if volatility else 0.0
    )

    anchor = dates[0]

    return {
        "assessment_time": assessment_time.isoformat(),
        "observation_date": anchor,
        "observations_used": len(dates),
        "window_days": (dates[0] - dates[-1]).days,
        "spread_bp": spreads[0],
        "zscore_60d": zscore,
        "score": score_funding(spreads[0], zscore),
        "sofr_publication_cutoff": (
            reference_rate_publication(
                "sofr", anchor
            ).isoformat()
        ),
        "effr_publication_cutoff": (
            reference_rate_publication(
                "effr", anchor
            ).isoformat()
        ),
        "calendar_version": CALENDAR_VERSION,
        "information_quality": "publication_adjusted",
        "intraday_vintage_verified": False,
        "research_only": True,
    }

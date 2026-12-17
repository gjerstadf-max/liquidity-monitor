"""Research-only publication-adjusted Repo Market Pressure."""

from decimal import Decimal

from backend.services.reference_rate_calendar import (
    CALENDAR_VERSION,
    expected_common_dates,
    reference_rate_publication,
)

from backend.scoring.factors import (
    score_repo_market_pressure,
    interpolate,
    REPO_OBFR_ANCHORS,
    REPO_SEGMENTATION_ANCHORS,
    REPO_IQR_ANCHORS,
    REPO_UPPER_TAIL_ANCHORS,
)


CORE_SYMBOLS = (
    "sofr",
    "obfr",
    "tgcr",
    "bgcr",
    "sofr_p25",
    "sofr_p75",
    "sofr_p99",
)

RATE_SYMBOLS = (
    "sofr", "obfr", "tgcr", "bgcr"
)


def calculate_repo_reconstruction(
    data,
    assessment_time,
):

    anchor = expected_common_dates(
        assessment_time,
        count=1,
        symbols=RATE_SYMBOLS,
    )[0]

    missing = [
        symbol
        for symbol in CORE_SYMBOLS
        if data.get(symbol, {}).get(anchor) is None
    ]

    if missing:
        raise RuntimeError(
            f"Missing expected repo observations "
            f"for {anchor}: {missing}"
        )

    def value(symbol):
        return Decimal(str(data[symbol][anchor]))

    bp = Decimal("100")

    inputs = {
        "sofr_obfr_bp": float(
            (value("sofr") - value("obfr")) * bp
        ),
        "sofr_tgcr_bp": float(
            (value("sofr") - value("tgcr")) * bp
        ),
        "sofr_bgcr_bp": float(
            (value("sofr") - value("bgcr")) * bp
        ),
        "sofr_iqr_bp": float(
            (value("sofr_p75") - value("sofr_p25")) * bp
        ),
        "sofr_upper_tail_bp": float(
            (value("sofr_p99") - value("sofr")) * bp
        ),
    }

    score = score_repo_market_pressure(**inputs)

    funding = interpolate(
        inputs["sofr_obfr_bp"],
        REPO_OBFR_ANCHORS,
    )

    segmentation = max(
        interpolate(
            inputs["sofr_tgcr_bp"],
            REPO_SEGMENTATION_ANCHORS,
        ),
        interpolate(
            inputs["sofr_bgcr_bp"],
            REPO_SEGMENTATION_ANCHORS,
        ),
    )

    dispersion = max(
        interpolate(
            inputs["sofr_iqr_bp"],
            REPO_IQR_ANCHORS,
        ),
        interpolate(
            inputs["sofr_upper_tail_bp"],
            REPO_UPPER_TAIL_ANCHORS,
        ),
    )

    convergence = 0.10 * min(
        funding,
        segmentation,
        dispersion,
    )

    uncapped = (
        0.40 * funding
        + 0.30 * segmentation
        + 0.30 * dispersion
        + convergence
    )

    return {
        "assessment_time": assessment_time.isoformat(),
        "observation_date": anchor,
        "score": score,
        "funding_dimension": funding,
        "segmentation_dimension": segmentation,
        "dispersion_dimension": dispersion,
        "funding_contribution": 0.40 * funding,
        "segmentation_contribution": 0.30 * segmentation,
        "dispersion_contribution": 0.30 * dispersion,
        "convergence_contribution": convergence,
        "cap_adjustment": score - uncapped,
        "publication_cutoffs": {
            symbol: reference_rate_publication(
                symbol, anchor
            ).isoformat()
            for symbol in RATE_SYMBOLS
        },
        **inputs,
        "calendar_version": CALENDAR_VERSION,
        "information_quality": "publication_adjusted",
        "intraday_vintage_verified": False,
        "research_only": True,
    }

"""Publication-aware reference-rate scoring in shadow mode.

Uses stored observations, not independently reconstructed
intraday publication vintages.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from backend.scoring.funding_reconstruction import (
    calculate_funding_reconstruction,
)

from backend.scoring.repo_reconstruction import (
    calculate_repo_reconstruction,
    CORE_SYMBOLS,
)

ET = ZoneInfo("America/New_York")

VERSION = "reference-rate-shadow-v1"

REQUIRED_SYMBOLS = tuple(
    sorted(set(CORE_SYMBOLS) | {"effr"})
)


def load_reference_rate_observations():

    from sqlalchemy import select

    from backend.database.connection import get_session

    from backend.database.models import (
        Indicator,
        Observation,
    )

    data = {
        symbol: {} for symbol in REQUIRED_SYMBOLS
    }

    with get_session() as session:

        rows = session.execute(
            select(
                Indicator.symbol,
                Observation.observation_date,
                Observation.value,
            )
            .join(
                Indicator,
                Observation.indicator_id == Indicator.id,
            )
            .where(
                Indicator.symbol.in_(REQUIRED_SYMBOLS)
            )
        ).all()

        for symbol, day, value in rows:

            if value is not None:
                data[symbol][day] = value

    return data


def calculate_reference_rate_shadow(
    data,
    assessment_time,
):

    if assessment_time.tzinfo is None:
        raise ValueError(
            "Timezone-aware assessment time required"
        )

    result = {
        "version": VERSION,
        "assessment_time":
            assessment_time.isoformat(),
        "mode": "shadow",
        "intraday_vintage_verified": False,
        "research_only": True,
    }

    try:

        funding = calculate_funding_reconstruction(
            data.get("sofr", {}),
            data.get("effr", {}),
            assessment_time,
        )

        result["funding_conditions"] = {
            **funding,
            "available": True,
            "error": None,
        }

    except Exception as exc:

        result["funding_conditions"] = {
            "available": False,
            "score": None,
            "error": f"{type(exc).__name__}: {exc}",
        }

    try:

        repo = calculate_repo_reconstruction(
            data,
            assessment_time,
        )

        # Supporting diagnostic, not a new weighted factor.

        internal_only = (
            repo["segmentation_dimension"]
            + repo["dispersion_dimension"]
        ) / 2

        result["repo_market_pressure"] = {
            **repo,
            "internal_only_score": internal_only,
            "available": True,
            "error": None,
        }

    except Exception as exc:

        result["repo_market_pressure"] = {
            "available": False,
            "score": None,
            "error": f"{type(exc).__name__}: {exc}",
        }

    result["complete"] = all(
        result[name]["available"]
        for name in (
            "funding_conditions",
            "repo_market_pressure",
        )
    )

    return result


def get_reference_rate_shadow(
    assessment_time=None,
):

    assessment_time = (
        assessment_time or datetime.now(ET)
    )

    data = load_reference_rate_observations()

    return calculate_reference_rate_shadow(
        data,
        assessment_time,
    )

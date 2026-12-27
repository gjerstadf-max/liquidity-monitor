"""Integrated publication-aligned liquidity pressure shadow model."""

from datetime import date, datetime, time, timedelta
from math import fsum, isfinite
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.database.models import Indicator, Observation

from backend.scoring.composite import FACTOR_WEIGHTS

from backend.scoring.reference_rate_shadow import (
    REQUIRED_SYMBOLS,
    calculate_reference_rate_shadow,
)

from backend.scoring.system_liquidity_pit import (
    calculate_pit_system_liquidity,
)

from backend.scoring.credit_funding_shadow import (
    get_credit_funding_shadow,
)

from backend.scoring.treasury_shadow import (
    CORE_SYMBOLS,
    calculate_treasury_intermediation,
    build_treasury_market_activity_model,
)

VERSION = "liquidity-pressure-integrated-shadow-v1"

ET = ZoneInfo("America/New_York")

# Preserve canonical production weights while adapting
# their names to the shadow factor identifier convention.
SHADOW_FACTOR_WEIGHTS = {
    name.strip().lower().replace(" ", "_"): weight
    for name, weight in FACTOR_WEIGHTS.items()
}

assert len(SHADOW_FACTOR_WEIGHTS) == len(FACTOR_WEIGHTS)



def dealer_holiday_release(release):
    """Frozen conservative holiday sensitivity convention."""

    month, day = release.month, release.day

    return (
        (month, day) in {
            (1, 1),
            (7, 4),
            (11, 11),
            (12, 25),
        }
        or (month == 11 and 22 <= day <= 28)
        or (
            release.year >= 2021
            and (month, day) == (6, 19)
        )
    )


def dealer_available_date(observation_date):

    release = observation_date + timedelta(days=8)

    return release + timedelta(
        days=1 + int(dealer_holiday_release(release))
    )


# Prospective operational freshness policy.
DEALER_FRESHNESS_POLICY_START = date(2026, 12, 28)


def expected_dealer_observation(assessment):

    candidate = assessment - timedelta(
        days=(assessment.weekday() - 2) % 7
    )

    for _ in range(5):

        if dealer_available_date(candidate) <= assessment:
            return candidate

        candidate -= timedelta(days=7)

    raise RuntimeError("Expected dealer observation unavailable")


def dealer_publication_freshness(observation, assessment):

    expected = expected_dealer_observation(assessment)
    age = (assessment - observation).days

    return {
        "freshness_policy": "publication_calendar_v1",
        "expected_observation_date": expected.isoformat(),
        "source_age_days": age,
        "operational_freshness_usable": (
            observation == expected
            and 0 <= age <= 16
        ),
    }


def load_observations(session, symbols):

    data = {symbol: {} for symbol in symbols}

    rows = session.execute(
        select(
            Indicator.symbol,
            Observation.observation_date,
            Observation.value,
        )
        .join(
            Observation,
            Observation.indicator_id == Indicator.id,
        )
        .where(Indicator.symbol.in_(symbols))
    ).all()

    for symbol, day, value in rows:

        if value is not None:
            data[symbol][day] = value

    return data


def unavailable(message):

    return {
        "available": False,
        "score": None,
        "error": str(message),
    }


def guarded(calculate):

    try:

        result = calculate()

        if not result.get(
            "operational_freshness_usable", True
        ):

            return {
                **result,
                "raw_score": result.get("score"),
                "score": None,
                "available": False,
                "error": "Operational freshness or coverage failed",
            }

        return {
            **result,
            "available": True,
            "error": None,
        }

    except (
        RuntimeError,
        ValueError,
        ArithmeticError,
        KeyError,
    ) as exc:

        return unavailable(
            f"{type(exc).__name__}: {exc}"
        )


def calculate_dealer_shadow(data, assessment):

    eligible = {
        symbol: {
            day: value
            for day, value in series.items()
            if dealer_available_date(day) <= assessment
        }
        for symbol, series in data.items()
    }

    selected = calculate_treasury_intermediation(
        eligible, assessment
    )

    nominal = calculate_treasury_intermediation(
        data, assessment
    )

    if assessment >= DEALER_FRESHNESS_POLICY_START:

        observation = date.fromisoformat(
            str(selected["observation_date"])
        )

        selected = {
            **selected,
            **dealer_publication_freshness(
                observation, assessment
            ),
        }

    return {
        **selected,
        "selected_method": "conservative_publication_scenario",
        "nominal_score": nominal["score"],
        "nominal_observation_date": nominal["observation_date"],
        "publication_scenario_effect": (
            selected["score"] - nominal["score"]
        ),
        "actual_release_verified": False,
    }


def calculate_system_shadow(session, assessment):

    result = calculate_pit_system_liquidity(
        session, assessment
    )

    return {
        **result,
        "score": result["buffer"]["score"],
        "exact_vintage_verified": True,
        "operational_freshness_usable": (
            result["observations_used"] == 52
        ),
        "information_quality": "exact_prior_day_vintage",
    }


def calculate_activity_shadow(records, assessment):

    result = build_treasury_market_activity_model(
        records
    )(assessment)

    issue_date = date.fromisoformat(
        result["latest_supply_issue_date"]
    )

    auction_date = date.fromisoformat(
        result["latest_absorption_auction_date"]
    )

    age = max(
        (assessment - issue_date).days,
        (assessment - auction_date).days,
    )

    return {
        **result,
        "source_age_days": age,
        "oldest_source_date": min(
            issue_date, auction_date
        ).isoformat(),
        "operational_freshness_usable": (
            result["operational_freshness_usable"]
            and 0 <= age <= 5
        ),
    }


def assemble_shadow(factors, assessment):

    weights = dict(SHADOW_FACTOR_WEIGHTS)

    assert abs(fsum(weights.values()) - 1.0) < 1e-10

    normalized = {}

    for name, weight in weights.items():

        factor = dict(
            factors.get(
                name,
                unavailable("Factor missing"),
            )
        )

        score = factor.get("score")

        usable = (
            factor.get("available") is True
            and factor.get(
                "operational_freshness_usable", True
            )
            and isinstance(score, (int, float))
            and not isinstance(score, bool)
            and isfinite(score)
            and 0 <= score <= 100
        )

        if not usable:

            factor["raw_score"] = factor.get(
                "raw_score", score
            )

            factor["score"] = None
            factor["available"] = False

            if not factor.get("error"):
                factor["error"] = (
                    "Invalid or unusable factor score"
                )

        factor["weight"] = weight

        factor["contribution"] = (
            weight * factor["score"]
            if usable else None
        )

        normalized[name] = factor

    missing = [
        name for name, factor in normalized.items()
        if not factor["available"]
    ]

    complete = not missing

    coverage = fsum(
        weights[name]
        for name in normalized
        if normalized[name]["available"]
    )

    composite = (
        fsum(
            factor["contribution"]
            for factor in normalized.values()
        )
        if complete else None
    )

    return {
        "version": VERSION,
        "assessment_date": assessment.isoformat(),
        "assessment_time": datetime.combine(
            assessment, time(9, 15), tzinfo=ET
        ).isoformat(),
        "vintage_date": (
            assessment - timedelta(days=1)
        ).isoformat(),
        "mode": "shadow",
        "model": "Model D",
        "score": composite,
        "coverage": coverage,
        "complete": complete,
        "available_factor_count": len(weights) - len(missing),
        "missing_factors": missing,
        "factor_weights": weights,
        "factors": normalized,
        "full_composite_exact_pit_verified": False,
        "intraday_vintage_verified": False,
        "research_only": True,
        "production_changed": False,
    }


def calculate_integrated_shadow(
    session,
    assessment,
    auction_records,
):

    assessment_time = datetime.combine(
        assessment,
        time(9, 15),
        tzinfo=ET,
    )

    reference_data = load_observations(
        session, REQUIRED_SYMBOLS
    )

    reference = calculate_reference_rate_shadow(
        reference_data, assessment_time
    )

    credit = get_credit_funding_shadow(
        session, assessment
    )

    dealer_data = load_observations(
        session, CORE_SYMBOLS
    )

    factors = {
        "funding_conditions":
            reference["funding_conditions"],

        "repo_market_pressure":
            reference["repo_market_pressure"],

        "system_liquidity":
            guarded(lambda: calculate_system_shadow(
                session, assessment
            )),

        "commercial_paper":
            credit["commercial_paper"],

        "bank_funding":
            credit["bank_funding"],

        "global_dollar_funding":
            credit["global_dollar_funding"],

        "treasury_intermediation":
            guarded(lambda: calculate_dealer_shadow(
                dealer_data, assessment
            )),

        "treasury_market_activity":
            guarded(lambda: calculate_activity_shadow(
                auction_records, assessment
            )),
    }

    assert set(factors) == set(SHADOW_FACTOR_WEIGHTS), (
        "Integrated factor names do not match canonical weights"
    )

    return assemble_shadow(factors, assessment)

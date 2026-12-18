"""Publication-aligned System Liquidity shadow service.

Uses normalized observations in billions of dollars.
Ordinary observations are not exact historical vintages.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.services.freshness import (
    expected_system_liquidity_observation_date,
)

from backend.scoring.factors import (
    score_system_liquidity,
)

from backend.scoring.treasury_cash_flow_v2 import (
    assess_treasury_cash_flow_v2,
)

VERSION = "system-liquidity-shadow-v1"

SYMBOLS = (
    "reserve_balances",
    "on_rrp",
    "tga_weekly_average",
)

ET = ZoneInfo("America/New_York")


def calculate_system_liquidity_shadow(
    data,
    assessment_date,
):

    cutoff = datetime.combine(
        assessment_date, time(9), tzinfo=ET
    )

    anchor = expected_system_liquidity_observation_date(
        now=cutoff
    )

    dates = [
        anchor - timedelta(weeks=i)
        for i in range(52)
    ]

    reserves = data.get("reserve_balances", {})
    rrp = data.get("on_rrp", {})
    tga = data.get("tga_weekly_average", {})

    def value(series, day):

        result = Decimal(str(series[day]))

        if not result.is_finite():
            raise ValueError(
                f"Nonfinite observation: {day}"
            )

        return result

    result = {
        "version": VERSION,
        "assessment_date": assessment_date.isoformat(),
        "observation_date": anchor.isoformat(),
        "anchor_policy": "09:00 Eastern",
        "information_quality": (
            "publication_aligned_stored_observations"
        ),
        "exact_vintage_verified": False,
        "research_only": True,
    }

    try:

        values = []
        rrp_dates = []

        for day in dates:

            if day not in reserves:
                raise RuntimeError(
                    f"Missing weekly reserves: {day}"
                )

            candidates = [
                d for d in rrp if d <= day
            ]

            if not candidates:
                raise RuntimeError(
                    f"Missing ON RRP: {day}"
                )

            rrp_date = max(candidates)

            if (day - rrp_date).days > 4:
                raise RuntimeError(
                    f"Stale ON RRP: {day}, {rrp_date}"
                )

            values.append(
                value(reserves, day)
                + value(rrp, rrp_date)
            )

            rrp_dates.append(rrp_date)

        current = values[0]

        percentile = (
            sum(v <= current for v in values)
            / 52 * 100
        )

        change4 = current - values[4]
        change13 = current - values[13]

        result.update({
            "available": True,
            "error": None,
            "observations_used": 52,
            "score": score_system_liquidity(
                float(percentile),
                float(change4),
                float(change13),
            ),
            "current_billions": float(current),
            "percentile_52w": percentile,
            "change_4w_billions": float(change4),
            "change_13w_billions": float(change13),
            "reserve_balances_billions": float(
                value(reserves, anchor)
            ),
            "on_rrp_billions": float(
                value(rrp, rrp_dates[0])
            ),
            "on_rrp_observation_date":
                rrp_dates[0].isoformat(),
            "maximum_rrp_lag_days": max(
                (d - r).days
                for d, r in zip(dates, rrp_dates)
            ),
        })

    except (RuntimeError, ValueError, ArithmeticError) as exc:

        result.update({
            "available": False,
            "score": None,
            "error": f"{type(exc).__name__}: {exc}",
        })

    # Independent diagnostic: never enters Model D.

    a4 = dates[4]
    a13 = dates[13]

    try:

        if not all(
            day in reserves and day in tga
            for day in (anchor, a4, a13)
        ):
            raise RuntimeError(
                "Missing aligned cash-flow observations"
            )

        cash = assess_treasury_cash_flow_v2(
            tga_change_4w_billions=float(
                value(tga, anchor) - value(tga, a4)
            ),
            reserves_change_4w_billions=float(
                value(reserves, anchor)
                - value(reserves, a4)
            ),
            tga_change_13w_billions=float(
                value(tga, anchor) - value(tga, a13)
            ),
            reserves_change_13w_billions=float(
                value(reserves, anchor)
                - value(reserves, a13)
            ),
        )

        result["treasury_cash_flow"] = cash.to_dict()

    except (RuntimeError, ValueError, ArithmeticError) as exc:

        result["treasury_cash_flow"] = {
            "available": False,
            "cash_flow_flag": None,
            "reason": str(exc),
        }

    return result


def get_system_liquidity_shadow(
    assessment_date=None,
):

    from sqlalchemy import select

    from backend.database.connection import get_session

    from backend.database.models import (
        Indicator,
        Observation,
    )

    assessment_date = (
        assessment_date or datetime.now(ET).date()
    )

    data = {symbol: {} for symbol in SYMBOLS}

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
            .where(Indicator.symbol.in_(SYMBOLS))
            .where(
                Observation.observation_date
                < assessment_date
            )
        ).all()

        for symbol, day, value in rows:

            if value is not None:
                data[symbol][day] = value

    return calculate_system_liquidity_shadow(
        data, assessment_date
    )

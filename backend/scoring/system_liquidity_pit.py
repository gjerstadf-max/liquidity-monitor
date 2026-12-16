"""Research-only point-in-time System Liquidity calculations."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.services.point_in_time import (
    load_exact_vintage_series,
)
from backend.services.freshness import (
    expected_system_liquidity_observation_date,
)
from backend.scoring.factors import (
    score_system_liquidity,
)
from backend.scoring.treasury_cash_flow_v2 import (
    assess_treasury_cash_flow_v2,
)


def calculate_pit_system_liquidity(
    session,
    as_of_date: date,
) -> dict:

    symbols = (
        "reserve_balances",
        "on_rrp",
        "tga",
    )

    data = {
        symbol: dict(
            load_exact_vintage_series(
                session,
                symbol,
                as_of_date,
            )
        )
        for symbol in symbols
    }

    replay_morning = datetime.combine(
        as_of_date,
        time(hour=9),
        tzinfo=ZoneInfo("America/New_York"),
    )

    anchor = (
        expected_system_liquidity_observation_date(
            now=replay_morning
        )
    )

    dates = [
        anchor - timedelta(weeks=i)
        for i in range(52)
    ]

    legacy = []
    buffer = []

    for day in dates:

        for symbol in (
            "reserve_balances",
            "tga",
        ):
            if day not in data[symbol]:
                raise RuntimeError(
                    f"Missing weekly observation: "
                    f"{symbol} {day}"
                )

        candidates = [
            d for d in data["on_rrp"]
            if d <= day
        ]

        if not candidates:
            raise RuntimeError(
                f"Missing ON RRP at {day}"
            )

        rrp_date = max(candidates)

        if (day - rrp_date).days > 4:
            raise RuntimeError(
                f"Stale ON RRP at {day}: "
                f"{rrp_date}"
            )

        reserves = data["reserve_balances"][day]
        rrp = data["on_rrp"][rrp_date]
        tga = data["tga"][day]

        buffer.append(reserves + rrp)
        legacy.append(reserves + rrp - tga)

    def summarize(values):

        current = values[0]

        percentile = (
            sum(v <= current for v in values)
            / len(values)
            * 100
        )

        change_4w = current - values[4]
        change_13w = current - values[13]

        score = score_system_liquidity(
            float(percentile),
            float(change_4w),
            float(change_13w),
        )

        return {
            "current_billions": float(current),
            "change_4w_billions": float(change_4w),
            "change_13w_billions": float(change_13w),
            "percentile_52w": percentile,
            "score": float(score),
        }

    reserves = data["reserve_balances"]

    a4 = anchor - timedelta(weeks=4)
    a13 = anchor - timedelta(weeks=13)

    try:
        weekly_tga = dict(
            load_exact_vintage_series(
                session,
                "tga_weekly_average",
                as_of_date,
            )
        )

        for day in (anchor, a4, a13):
            if day not in weekly_tga:
                raise RuntimeError(
                    f"Missing weekly-average TGA: {day}"
                )

    except RuntimeError as exc:
        cash_flow_result = {
            "available": False,
            "reason": str(exc),
            "cash_flow_flag": None,
        }

    else:
        cash_flow = assess_treasury_cash_flow_v2(
            tga_change_4w_billions=float(
                weekly_tga[anchor] - weekly_tga[a4]
            ),
            reserves_change_4w_billions=float(
                reserves[anchor] - reserves[a4]
            ),
            tga_change_13w_billions=float(
                weekly_tga[anchor] - weekly_tga[a13]
            ),
            reserves_change_13w_billions=float(
                reserves[anchor] - reserves[a13]
            ),
        )

        cash_flow_result = cash_flow.to_dict()

    return {
        "assessment_date": as_of_date.isoformat(),
        "vintage_date": (
            as_of_date - timedelta(days=1)
        ).isoformat(),
        "observation_date": anchor.isoformat(),
        "observations_used": len(dates),
        "legacy": summarize(legacy),
        "buffer": summarize(buffer),
        "treasury_cash_flow": cash_flow_result,
        "on_rrp_source": "ALFRED RRPONTSYD",
        "research_only": True,
    }

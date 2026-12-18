from datetime import date, timedelta
from decimal import Decimal
from copy import deepcopy

import pytest

from backend.scoring.system_liquidity_shadow import (
    calculate_system_liquidity_shadow,
)

DAY = date(2026, 12, 18)
ANCHOR = date(2026, 12, 16)


def sample_data():

    dates = [
        ANCHOR - timedelta(weeks=i)
        for i in range(52)
    ]

    return {
        "reserve_balances": {
            day: Decimal("3000")
            for day in dates
        },
        "on_rrp": {
            day: Decimal("5")
            for day in dates
        },
        "tga_weekly_average": {
            day: Decimal("800")
            for day in dates
        },
    }


def test_complete_system_liquidity():

    result = calculate_system_liquidity_shadow(
        sample_data(), DAY
    )

    assert result["available"]
    assert result["observations_used"] == 52
    assert result["current_billions"] == 3005
    assert result["score"] == 0
    assert result["percentile_52w"] == 100
    assert not result["exact_vintage_verified"]


def test_missing_weekly_reserves():

    data = sample_data()

    del data["reserve_balances"][
        ANCHOR - timedelta(weeks=3)
    ]

    result = calculate_system_liquidity_shadow(
        data, DAY
    )

    assert not result["available"]
    assert result["score"] is None


def test_missing_historical_week():

    data = sample_data()

    del data["reserve_balances"][
        ANCHOR - timedelta(weeks=51)
    ]

    result = calculate_system_liquidity_shadow(
        data, DAY
    )

    assert not result["available"]


@pytest.mark.parametrize(
    "lag,available",
    [(4, True), (5, False)],
)
def test_rrp_alignment(lag, available):

    data = sample_data()

    data["on_rrp"] = {
        day - timedelta(days=lag): value
        for day, value in data["on_rrp"].items()
    }

    result = calculate_system_liquidity_shadow(
        data, DAY
    )

    assert result["available"] is available


def test_tga_not_required_for_model_d():

    data = sample_data()

    baseline = calculate_system_liquidity_shadow(
        data, DAY
    )

    del data["tga_weekly_average"]

    result = calculate_system_liquidity_shadow(
        data, DAY
    )

    assert result["available"]
    assert result["score"] == baseline["score"]

    cash = result["treasury_cash_flow"]

    assert not cash["available"]
    assert cash["cash_flow_flag"] is None


def test_future_observations_excluded():

    data = sample_data()

    baseline = calculate_system_liquidity_shadow(
        data, DAY
    )

    changed = deepcopy(data)

    for series in changed.values():

        series[date(2026, 12, 23)] = (
            Decimal("99999")
        )

    assert calculate_system_liquidity_shadow(
        changed, DAY
    ) == baseline


def test_exact_four_week_contraction():

    data = sample_data()

    data["reserve_balances"][ANCHOR] = (
        Decimal("2800")
    )

    result = calculate_system_liquidity_shadow(
        data, DAY
    )

    assert result["available"]
    assert result["change_4w_billions"] == -200
    assert result["change_13w_billions"] == -200
    assert result["score"] > 0

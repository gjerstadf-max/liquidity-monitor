from datetime import date, timedelta

import pytest

from backend.scoring.credit_funding_shadow import (
    calculate_commercial_paper,
    calculate_global_dollar_funding,
    calculate_bank_funding,
    previous_business_day,
)

DAY = date(2026, 12, 18)
ANCHOR = date(2026, 12, 16)
DEPOSIT = date(2026, 12, 2)


def cp_data(lag=0, count=60):

    anchor = ANCHOR

    for _ in range(lag):
        anchor = previous_business_day(anchor)

    days = [anchor]

    for _ in range(count - 1):
        days.append(previous_business_day(days[-1]))

    return {
        "cp_aa_nonfinancial_30d": {
            d: 4.21 for d in days
        },
        "cp_a2p2_nonfinancial_30d": {
            d: 4.54 for d in days
        },
    }


def test_cp_complete():

    result = calculate_commercial_paper(cp_data(), DAY)

    assert result["observations_used"] == 60
    assert result["spread_bp"] == 33
    assert result["score"] == pytest.approx(6.6)
    assert result["additional_lag_business_days"] == 0


@pytest.mark.parametrize("lag", [1, 2])
def test_cp_permitted_lag(lag):

    result = calculate_commercial_paper(
        cp_data(lag=lag), DAY
    )

    assert result["additional_lag_business_days"] == lag


def test_cp_stale():

    with pytest.raises(RuntimeError, match="stale"):
        calculate_commercial_paper(cp_data(lag=3), DAY)


def test_cp_incomplete_history():

    with pytest.raises(RuntimeError, match="history"):
        calculate_commercial_paper(cp_data(count=59), DAY)


def test_cp_future_observation_excluded():

    data = cp_data()
    baseline = calculate_commercial_paper(data, DAY)

    for series in data.values():
        series[DAY] = 99

    assert calculate_commercial_paper(data, DAY) == baseline


def global_data():

    return {
        "central_bank_liquidity_swaps": {
            ANCHOR: .114
        },
        "fima_repo": {
            ANCHOR: .001
        },
    }


def test_global_complete():

    result = calculate_global_dollar_funding(
        global_data(), DAY
    )

    assert result["score"] == pytest.approx(.286)


def test_global_independent_dates():

    data = global_data()

    data["fima_repo"] = {
        ANCHOR - timedelta(weeks=1): .001
    }

    result = calculate_global_dollar_funding(data, DAY)

    assert result["score"] == pytest.approx(.286)
    assert result["swap_date"] != result["fima_date"]


def test_global_missing_fima():

    data = global_data()
    del data["fima_repo"]

    with pytest.raises(RuntimeError, match="FIMA"):
        calculate_global_dollar_funding(data, DAY)


def test_global_pre_fima():

    assessment = date(2019, 8, 30)

    result = calculate_global_dollar_funding(
        {
            "central_bank_liquidity_swaps": {
                date(2019, 8, 28): 1
            }
        },
        assessment,
    )

    assert not result["fima_applicable"]
    assert result["fima_date"] is None
    assert result["fima_repo_billions"] == 0


def test_global_stale():

    data = global_data()

    data["fima_repo"] = {
        ANCHOR - timedelta(weeks=3): .001
    }

    with pytest.raises(RuntimeError, match="source age"):
        calculate_global_dollar_funding(data, DAY)


def bank_data():

    dates = [
        DEPOSIT - timedelta(weeks=w)
        for w in range(14)
    ]

    return {
        "fed_primary_credit": {ANCHOR: 10},
        "bank_deposits_small": {
            d: 5000 for d in dates
        },
        "bank_deposits_large": {
            d: 15000 for d in dates
        },
        "bank_large_time_deposits_small": {
            d: 500 for d in dates
        },
    }


def test_bank_complete():

    result = calculate_bank_funding(bank_data(), DAY)

    assert result["aligned_deposit_weeks"] == 14
    assert result["primary_credit_pct_deposits"] == .05
    assert result["small_bank_deposits_4w_pct"] == 0


def test_bank_missing_interior_week():

    data = bank_data()

    del data["bank_deposits_small"][
        DEPOSIT - timedelta(weeks=3)
    ]

    with pytest.raises(RuntimeError, match="history"):
        calculate_bank_funding(data, DAY)


def test_bank_optional_time_deposits():

    data = bank_data()
    baseline = calculate_bank_funding(data, DAY)

    del data["bank_large_time_deposits_small"]

    result = calculate_bank_funding(data, DAY)

    assert result["score"] == baseline["score"]
    assert result["time_deposit_share_pct"] is None


def test_bank_stale_deposits():

    data = bank_data()

    for symbol in (
        "bank_deposits_small",
        "bank_deposits_large",
    ):
        data[symbol] = {
            d - timedelta(weeks=2): v
            for d, v in data[symbol].items()
        }

    with pytest.raises(RuntimeError, match="source age"):
        calculate_bank_funding(data, DAY)

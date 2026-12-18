from datetime import date, timedelta
from copy import deepcopy

import pytest

from backend.scoring.treasury_shadow import (
    CORE_SYMBOLS,
    calculate_treasury_intermediation,
    build_treasury_market_activity_model,
    reporting_regime,
)

DAY = date(2026, 12, 18)
ANCHOR = date(2026, 12, 9)


def dealer_data():

    dates = [
        ANCHOR - timedelta(weeks=i)
        for i in range(57)
    ]

    return {
        symbol: {
            d: 100 + j
            for j, d in enumerate(dates)
        }
        for symbol in CORE_SYMBOLS
    }


def test_dealer_complete():

    result = calculate_treasury_intermediation(
        dealer_data(), DAY
    )

    assert result["observations_used"] == 56
    assert result["observation_date"] == str(ANCHOR)
    assert result["operational_freshness_usable"]


def test_dealer_missing_week():

    data = dealer_data()

    del data[CORE_SYMBOLS[0]][
        ANCHOR - timedelta(weeks=3)
    ]

    with pytest.raises(RuntimeError, match="56-week"):
        calculate_treasury_intermediation(data, DAY)


def test_dealer_same_day_release_excluded():

    data = dealer_data()

    baseline = calculate_treasury_intermediation(
        data, DAY
    )

    changed = deepcopy(data)

    for series in changed.values():
        series[date(2026, 12, 16)] = 99999

    assert calculate_treasury_intermediation(
        changed, DAY
    ) == baseline


def test_dealer_delayed_scenario():

    result = calculate_treasury_intermediation(
        dealer_data(),
        DAY,
        extra_delay_days=7,
    )

    assert result["observation_date"] == "2026-12-02"
    assert result["source_age_days"] == 16
    assert not result["operational_freshness_usable"]


def test_reporting_regimes():

    assert reporting_regime(
        date(2022, 1, 4)
    ) == "SBN2015"

    assert reporting_regime(
        date(2022, 1, 5)
    ) == "SBN2022"

    assert reporting_regime(
        date(2024, 7, 3)
    ) == "SBN2024"


def auction_data():

    terms = [
        "4-Week", "8-Week",
        "13-Week", "26-Week",
    ]

    records = []

    for week in range(120):

        d = DAY - timedelta(
            days=1, weeks=week
        )

        for i, term in enumerate(terms):

            records.append({
                "cusip": f"{week:06d}{i:03d}",
                "auction_date": d,
                "issue_date": d,
                "security_term": term,
                "cash_management_bill": False,
                "offering_amount_dollars": 50e9,
                "competitive_accepted_dollars": 50e9,
                "primary_dealer_accepted_dollars": 10e9,
                "bid_to_cover_ratio": 2.5,
                "results_populated": True,
            })

    return records


def test_auction_complete():

    result = build_treasury_market_activity_model(
        auction_data()
    )(DAY)

    assert result["operational_freshness_usable"]
    assert result["supply_reference_weeks"] == 52
    assert result["auctions_used"] == 16
    assert result["gross_supply_billions"] == 800


def test_duplicate_auction_rejected():

    data = auction_data()
    data.append(data[0].copy())

    with pytest.raises(RuntimeError, match="Duplicate"):
        build_treasury_market_activity_model(data)


def test_missing_recent_auction_results():

    data = auction_data()
    data[0]["results_populated"] = False
    data[0]["bid_to_cover_ratio"] = None

    result = build_treasury_market_activity_model(
        data
    )(DAY)

    assert not result["operational_freshness_usable"]
    assert result["missing_recent_results"]


def test_same_day_auction_results_excluded():

    data = auction_data()

    current = data[0].copy()
    current["cusip"] = "999999999"
    current["auction_date"] = DAY
    current["issue_date"] = DAY + timedelta(days=3)

    data.append(current)

    baseline = build_treasury_market_activity_model(
        data
    )(DAY)

    changed = deepcopy(data)
    changed[-1]["bid_to_cover_ratio"] = 0.1

    result = build_treasury_market_activity_model(
        changed
    )(DAY)

    assert result == baseline

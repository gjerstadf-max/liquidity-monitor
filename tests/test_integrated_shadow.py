from datetime import date

import pytest

from backend.scoring.composite import FACTOR_WEIGHTS

from backend.scoring.integrated_shadow import (
    assemble_shadow,
    dealer_available_date,
)

DAY = date(2026, 12, 18)


def factor_data():

    scores = {
        "funding_conditions": 25,
        "repo_market_pressure": 31.05,
        "system_liquidity": .2717,
        "commercial_paper": 6.6,
        "bank_funding": 12.996546204105352,
        "global_dollar_funding": .286,
        "treasury_intermediation": 3.5000556728764747,
        "treasury_market_activity": 9.457206168708753,
    }

    return {
        name: {
            "available": True,
            "score": score,
            "error": None,
        }
        for name, score in scores.items()
    }


def test_complete_composite():

    result = assemble_shadow(factor_data(), DAY)

    assert result["complete"]
    assert result["coverage"] == pytest.approx(1)
    assert result["score"] == pytest.approx(
        13.016658588212881,
        abs=1e-8,
    )


def test_missing_factor():

    data = factor_data()
    del data["bank_funding"]

    result = assemble_shadow(data, DAY)

    assert not result["complete"]
    assert result["score"] is None
    assert result["coverage"] == pytest.approx(.9)
    assert "bank_funding" in result["missing_factors"]


def test_stale_factor():

    data = factor_data()

    data["treasury_intermediation"][
        "operational_freshness_usable"
    ] = False

    result = assemble_shadow(data, DAY)

    assert result["score"] is None
    assert result["coverage"] == pytest.approx(.85)


@pytest.mark.parametrize(
    "invalid", [float("nan"), float("inf"), -1, 101]
)
def test_invalid_score(invalid):

    data = factor_data()
    data["commercial_paper"]["score"] = invalid

    result = assemble_shadow(data, DAY)

    assert not result["complete"]
    assert result["score"] is None


def test_no_reweighting():

    data = factor_data()
    del data["system_liquidity"]

    result = assemble_shadow(data, DAY)

    assert result["factor_weights"] == {
        name.strip().lower().replace(" ", "_"): weight
        for name, weight in FACTOR_WEIGHTS.items()
    }
    assert result["score"] is None

    assert result["factors"]["funding_conditions"][
        "contribution"
    ] == pytest.approx(5)


def test_normal_dealer_release():

    assert dealer_available_date(
        date(2026, 12, 9)
    ) == date(2026, 12, 18)


def test_thanksgiving_dealer_release():

    assert dealer_available_date(
        date(2026, 11, 18)
    ) == date(2026, 11, 28)


def test_information_quality():

    result = assemble_shadow(factor_data(), DAY)

    assert not result["full_composite_exact_pit_verified"]
    assert not result["intraday_vintage_verified"]
    assert result["research_only"]
    assert not result["production_changed"]

import pytest

from backend.scoring.composite import (
    FACTOR_WEIGHTS,
    calculate_liquidity_pressure_score,
)


def test_weights_total_100_percent():
    assert sum(FACTOR_WEIGHTS.values()) == pytest.approx(1.0)


def test_all_normal():
    scores = {name: 0 for name in FACTOR_WEIGHTS}

    result = calculate_liquidity_pressure_score(scores)

    assert result.complete
    assert result.value == pytest.approx(0)


def test_all_maximum_stress():
    scores = {name: 100 for name in FACTOR_WEIGHTS}

    result = calculate_liquidity_pressure_score(scores)

    assert result.value == pytest.approx(100)


def test_funding_contribution():
    scores = {name: 0 for name in FACTOR_WEIGHTS}
    scores["Funding Conditions"] = 100

    result = calculate_liquidity_pressure_score(scores)

    assert result.value == pytest.approx(20)


def test_missing_factor_does_not_become_zero():
    scores = {name: 25 for name in FACTOR_WEIGHTS}
    scores["Treasury Market Activity"] = None

    result = calculate_liquidity_pressure_score(scores)

    assert not result.complete
    assert result.value is None
    assert result.coverage == pytest.approx(0.90)
    assert result.missing_factors == (
        "Treasury Market Activity",
    )


def test_invalid_severity_rejected():
    scores = {name: 0 for name in FACTOR_WEIGHTS}
    scores["Repo Market Pressure"] = 105

    with pytest.raises(ValueError):
        calculate_liquidity_pressure_score(scores)


def test_score_increases_with_pressure():
    scores = {name: 10 for name in FACTOR_WEIGHTS}

    before = calculate_liquidity_pressure_score(scores)

    scores["Bank Funding"] = 50

    after = calculate_liquidity_pressure_score(scores)

    assert after.value > before.value

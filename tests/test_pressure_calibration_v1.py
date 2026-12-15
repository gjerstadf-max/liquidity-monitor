"""Pure classification tests; no database, network or production app needed."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from backend.scoring.calibration_v1 import (
    FACTOR_WEIGHTS,
    assess_pressure_v1,
    global_dollar_support_weekly_direction,
)


def _report(composite=10.0, scores=None, coverage=1.0):
    values = {name: 0.0 for name in FACTOR_WEIGHTS}
    if scores:
        values.update(scores)
    observations = [
        SimpleNamespace(
            name=name,
            score=value,
            observation_date=date(2026, 11, 30),
            source_dates={name.lower().replace(" ", "_"): date(2026, 11, 30)},
        )
        for name, value in values.items()
    ]
    return SimpleNamespace(
        observations=observations,
        composite=SimpleNamespace(value=composite, coverage=coverage),
    )


@pytest.mark.parametrize("score,expected", [
    (0, "Normal"), (14.999, "Normal"),
    (15, "Watch"), (24.999, "Watch"),
    (25, "Stressed"), (100, "Stressed"),
])
def test_classification_boundaries(score, expected):
    result = assess_pressure_v1(_report(composite=score))
    assert result.classification == expected
    assert result.score == score


def test_incomplete_coverage_cannot_publish_composite_or_alerts():
    report = _report(composite=None, coverage=.92, scores={"Commercial Paper": None})
    result = assess_pressure_v1(report)
    assert result.classification == "Unavailable"
    assert result.score is None
    assert result.alerts == ()
    assert result.missing_factors == ("Commercial Paper",)


def test_nonnull_composite_still_unavailable_if_coverage_incomplete():
    result = assess_pressure_v1(_report(composite=35, coverage=.92))
    assert result.classification == "Unavailable"
    assert result.score is None


def test_severe_single_channel_does_not_override_watch():
    result = assess_pressure_v1(_report(
        composite=20.50, scores={"Bank Funding": 98.43}
    ))
    assert result.classification == "Watch"
    assert [a.title for a in result.alerts] == ["Acute Bank Funding"]


def test_two_factors_not_multi_factor_even_if_breadth_large():
    result = assess_pressure_v1(_report(
        composite=34.10,
        scores={"Funding Conditions": 95, "Repo Market Pressure": 54.95},
    ))
    assert result.classification == "Stressed"
    assert result.factor_count_ge_50 == 2
    assert result.weighted_breadth_ge_50 == .35
    assert [a.title for a in result.alerts] == ["Acute Funding Conditions"]


def test_three_factor_pressure_and_stock_alerts_are_separate():
    result = assess_pressure_v1(_report(
        composite=46.83,
        scores={
            "Funding Conditions": 100,
            "Repo Market Pressure": 69.80,
            "System Liquidity": 85.42,
        },
    ))
    assert result.classification == "Stressed"
    assert result.factor_count_ge_50 == 3
    assert result.weighted_breadth_ge_50 == .50
    assert [a.code for a in result.alerts] == [
        "acute_market_channel", "multi_factor_pressure", "severe_liquidity_stock"
    ]


def test_global_dollar_support_alert_not_acute_market_alert():
    result = assess_pressure_v1(_report(
        composite=18.91, scores={"Global Dollar Funding": 96.67}
    ), global_dollar_weekly_direction="decreasing")
    assert [a.code for a in result.alerts] == ["extraordinary_dollar_support"]
    assert "decreasing" in result.alerts[0].detail


def test_very_high_stock_alone_does_not_become_stressed():
    result = assess_pressure_v1(_report(
        composite=21.25, scores={"System Liquidity": 92.60}
    ))
    assert result.classification == "Watch"
    assert [a.code for a in result.alerts] == ["severe_liquidity_stock"]


def test_metadata_is_serializable_and_contains_source_dates():
    result = assess_pressure_v1(_report())
    payload = result.to_dict()
    assert payload["version"].endswith("shadow")
    assert payload["factor_observation_dates"]["Funding Conditions"] == "2026-11-30"
    assert payload["factor_source_dates"]["Funding Conditions"] == {
        "funding_conditions": "2026-11-30"
    }
    assert isinstance(payload["alerts"], tuple)  # asdict preserves tuple


def test_invalid_factor_rejected():
    report = _report()
    report.observations.append(SimpleNamespace(name="Unexpected", score=20))
    with pytest.raises(ValueError, match="Unknown factor"):
        assess_pressure_v1(report)


def test_out_of_range_factor_rejected():
    with pytest.raises(ValueError, match="between 0 and 100"):
        assess_pressure_v1(_report(scores={"Funding Conditions": 101}))


@pytest.mark.parametrize("previous,current,expected", [
    ("100", "105", "increasing"),
    ("100", "95", "decreasing"),
    ("100", "100", "unchanged"),
])
def test_support_direction(previous, current, expected):
    stats = SimpleNamespace(
        swap_previous_billions=previous, swap_usage_billions=current,
        fima_previous_billions="0", fima_repo_billions="0",
        fima_date=date(2020, 5, 6),
    )
    assert global_dollar_support_weekly_direction(stats) == expected


def test_support_direction_missing_previous_returns_unknown():
    stats = SimpleNamespace(swap_previous_billions=None)
    assert global_dollar_support_weekly_direction(stats) is None

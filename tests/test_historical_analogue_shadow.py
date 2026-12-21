from datetime import date

import pytest

from backend.research.historical_analogue_shadow import (
    FACTORS,
    index_weeks,
    trajectory,
    distance,
)


def holiday_weeks():

    dates = [
        date(2026, 5, 22),
        date(2026, 5, 29),
        date(2026, 6, 5),
        date(2026, 6, 12),
        date(2026, 6, 18),
    ]

    return [
        {
            "assessment_date": d,
            "scores": {f: float(i) for f in FACTORS},
            "cp_usable": True,
            "composite": float(i),
        }
        for i, d in enumerate(dates)
    ]


def test_holiday_adjusted_window():

    result = trajectory(
        index_weeks(holiday_weeks()),
        date(2026, 6, 18),
    )

    assert result["full_trajectory_window_usable"]
    assert result["feature_start"] == "2026-05-22"

    assert all(
        v == 4
        for v in result["changes_4w"].values()
    )


def test_missing_calendar_week():

    rows = holiday_weeks()
    del rows[2]

    result = trajectory(
        index_weeks(rows),
        date(2026, 6, 18),
    )

    assert not result["full_trajectory_window_usable"]

    assert any(
        p["reason"] == "assessment_missing"
        for p in result["quality_problems"]
    )


def test_incomplete_intermediate_week():

    rows = holiday_weeks()

    rows[2]["scores"]["treasury_intermediation"] = None

    result = trajectory(
        index_weeks(rows),
        date(2026, 6, 18),
    )

    assert not result["full_trajectory_window_usable"]


def test_missing_assessment_date():

    result = trajectory(
        index_weeks(holiday_weeks()),
        date(2026, 6, 19),
    )

    assert not result["full_trajectory_window_usable"]


def test_cp_quality_safeguard():

    rows = holiday_weeks()
    rows[1]["cp_usable"] = False

    result = trajectory(
        index_weeks(rows),
        date(2026, 6, 18),
    )

    assert not result["full_trajectory_window_usable"]


def test_identical_trajectory_distance():

    result = trajectory(
        index_weeks(holiday_weeks()),
        date(2026, 6, 18),
    )

    assert distance(result, result) == (0, 0, 0)

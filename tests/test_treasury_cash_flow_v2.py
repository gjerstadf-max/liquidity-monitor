"""Pure tests; no DB, network or existing scoring path required."""
from __future__ import annotations

import json
import math

import pytest

from backend.scoring.treasury_cash_flow_v2 import (
    THRESHOLDS, VERSION, assess_treasury_cash_flow_v2,
)


def score(j4, j13):
    # Represent a given joint pressure using growing TGA and falling reserves.
    return assess_treasury_cash_flow_v2(
        tga_change_4w_billions=j4,
        reserves_change_4w_billions=-j4,
        tga_change_13w_billions=j13,
        reserves_change_13w_billions=-j13,
    )


@pytest.mark.parametrize("label,j4,j13,expected", [
    ("2022-01-14",277.9,220.9,True),
    ("2022-02-11",201.6,397.1,True),
    ("2022-05-13",398.4,259.3,True),
    ("2023-07-14",158.7,247.4,True),
    ("2025-09-12",159.3,246.3,True),
    ("2025-10-10",135.2,331.8,True),
    ("2025-11-14",144.2,449.5,True),
    ("below_both",50.0,100.0,False),
    ("long_only_no_recent",0.0,350.0,False),
    ("recent_only",150.0,100.0,False),
])
def test_replay_cases(label, j4, j13, expected):
    result = score(j4,j13)
    assert result.cash_flow_flag is expected, label


def test_joint_pressure_requires_both_tga_and_reserve_contraction():
    result = assess_treasury_cash_flow_v2(
        tga_change_4w_billions=200,
        reserves_change_4w_billions=20,
        tga_change_13w_billions=300,
        reserves_change_13w_billions=100,
    )
    assert result.joint_4w_billions == 0
    assert result.joint_13w_billions == 0
    assert result.cash_flow_flag is False


def test_joint_pressure_uses_lesser_of_tga_rise_reserve_fall():
    result = assess_treasury_cash_flow_v2(
        tga_change_4w_billions=168,
        reserves_change_4w_billions=-159.3,
        tga_change_13w_billions=339.4,
        reserves_change_13w_billions=-246.3,
    )
    assert result.joint_4w_billions == pytest.approx(159.3)
    assert result.joint_13w_billions == pytest.approx(246.3)


def test_provisional_threshold_edges():
    assert score(THRESHOLDS.four_week_p90, THRESHOLDS.thirteen_week_p90).cash_flow_flag
    assert score(THRESHOLDS.four_week_p75, THRESHOLDS.thirteen_week_p95).cash_flow_flag
    assert not score(THRESHOLDS.four_week_p75 - 0.01, THRESHOLDS.thirteen_week_p95).cash_flow_flag


def test_missing_inputs_mark_unavailable_not_false():
    result = assess_treasury_cash_flow_v2(
        tga_change_4w_billions=None,
        reserves_change_4w_billions=-150,
        tga_change_13w_billions=300,
        reserves_change_13w_billions=-250,
    )
    assert result.available is False
    assert result.cash_flow_flag is None


def test_bad_values_rejected():
    with pytest.raises(ValueError, match="finite"):
        score(float("nan"), 300)


def test_json_serializable_and_standalone():
    result = score(150, 200)
    assert result.version == VERSION
    assert json.loads(json.dumps(result.to_dict()))["cash_flow_flag"] is True


def test_below_90th_not_flagged_despite_nonzero_joint():
    assert not score(100, 150).cash_flow_flag

"""Research-only Treasury cash-flow co-movement diagnostic for v2 shadow tests.

Measures *simultaneous* TGA accumulation and reserve depletion; it is not a
causal allocation of reserve changes to the Treasury, a forecast, or a ninth
component of the eight-factor Liquidity Pressure Score.

Inputs are aligned weekly-average balance observations in billions of USD.
The caller must enforce observation availability/publication-date policy.
This module never calls external services and never mutates the database.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Any

VERSION = "treasury-cash-flow-v2.0-shadow"


@dataclass(frozen=True)
class TreasuryCashFlowThresholds:
    # Historical percentiles estimated from 94 second-Friday dates, 2019-2026.
    four_week_p75: float = 29.6
    four_week_p90: float = 141.5
    thirteen_week_p90: float = 168.5
    thirteen_week_p95: float = 279.2


THRESHOLDS = TreasuryCashFlowThresholds()


@dataclass(frozen=True)
class TreasuryCashFlowAssessment:
    version: str
    available: bool
    joint_4w_billions: float | None
    joint_13w_billions: float | None
    tga_change_4w_billions: float | None
    reserves_change_4w_billions: float | None
    tga_change_13w_billions: float | None
    reserves_change_13w_billions: float | None
    elevated_recent: bool | None
    elevated_sustained: bool | None
    cash_flow_flag: bool | None
    interpretation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _finite(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid {label}: {value!r}") from exc
    if not isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _joint(tga_change: float, reserve_change: float) -> float:
    return max(0.0, min(tga_change, -reserve_change))


def assess_treasury_cash_flow_v2(
    *,
    tga_change_4w_billions: float | None,
    reserves_change_4w_billions: float | None,
    tga_change_13w_billions: float | None,
    reserves_change_13w_billions: float | None,
    thresholds: TreasuryCashFlowThresholds = THRESHOLDS,
) -> TreasuryCashFlowAssessment:
    """Flag joint pressure, not independent high TGA or low reserve levels.

    Missing input -> unavailable (not false). Caller must supply aligned,
    sufficiently fresh weekly-average TGA and reserve observations.
    """
    inputs = (
        tga_change_4w_billions, reserves_change_4w_billions,
        tga_change_13w_billions, reserves_change_13w_billions,
    )
    if any(v is None for v in inputs):
        return TreasuryCashFlowAssessment(
            version=VERSION, available=False,
            joint_4w_billions=None, joint_13w_billions=None,
            tga_change_4w_billions=None, reserves_change_4w_billions=None,
            tga_change_13w_billions=None, reserves_change_13w_billions=None,
            elevated_recent=None, elevated_sustained=None, cash_flow_flag=None,
            interpretation="Unavailable: aligned weekly inputs are incomplete.",
        )

    t4, r4, t13, r13 = (
        _finite(v, name) for v, name in zip(inputs, (
            "TGA four-week change", "reserve four-week change",
            "TGA thirteen-week change", "reserve thirteen-week change",
        ))
    )
    j4 = _joint(t4, r4)
    j13 = _joint(t13, r13)
    recent = j4 >= thresholds.four_week_p90
    sustained = j13 >= thresholds.thirteen_week_p90
    flagged = (recent and sustained) or (
        j13 >= thresholds.thirteen_week_p95
        and j4 >= thresholds.four_week_p75
    )

    explanation = (
        "Treasury cash-flow co-movement flag: unusual simultaneous TGA "
        "accumulation and reserve depletion. Not evidence of causation or "
        "systemic funding stress by itself."
        if flagged else
        "No Treasury cash-flow co-movement flag under the provisional v2 rule."
    )
    return TreasuryCashFlowAssessment(
        version=VERSION, available=True,
        joint_4w_billions=j4, joint_13w_billions=j13,
        tga_change_4w_billions=t4, reserves_change_4w_billions=r4,
        tga_change_13w_billions=t13, reserves_change_13w_billions=r13,
        elevated_recent=recent, elevated_sustained=sustained,
        cash_flow_flag=flagged, interpretation=explanation,
    )

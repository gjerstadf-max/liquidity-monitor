"""Liquidity Pressure Score v1: classification and diagnostic overlays.

This module does not calculate or alter the underlying eight-factor score.
It does not change the pre-existing deterministic funding/system verdict.

Research/shadow configuration: historical replay publication-time integrity
has not been fully audited. No production classification is replaced here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from math import isfinite
from types import MappingProxyType
from typing import Any, Mapping


CALIBRATION_VERSION = "liquidity-pressure-v1.0-shadow"

# Existing model weights, not reoptimized or replaced.
FACTOR_WEIGHTS: Mapping[str, float] = MappingProxyType({
    "Funding Conditions": 0.20,
    "System Liquidity": 0.15,
    "Repo Market Pressure": 0.15,
    "Treasury Intermediation": 0.15,
    "Treasury Market Activity": 0.10,
    "Commercial Paper": 0.08,
    "Bank Funding": 0.10,
    "Global Dollar Funding": 0.07,
})

ACUTE_MARKET_CHANNELS = (
    "Funding Conditions",
    "Repo Market Pressure",
    "Treasury Intermediation",
    "Bank Funding",
)


@dataclass(frozen=True)
class CalibrationV1:
    version: str = CALIBRATION_VERSION
    watch_min: float = 15.0
    stressed_min: float = 25.0
    acute_market_min: float = 80.0
    multi_factor_min: float = 50.0
    multi_factor_count_min: int = 3
    multi_factor_weight_min: float = 0.30
    severe_liquidity_stock_min: float = 80.0
    extraordinary_dollar_support_min: float = 80.0


CONFIG = CalibrationV1()


@dataclass(frozen=True)
class DiagnosticAlert:
    code: str
    title: str
    detail: str


@dataclass(frozen=True)
class PressureV1Assessment:
    version: str
    score: float | None
    classification: str
    coverage: float
    complete: bool
    factor_count_ge_50: int | None
    weighted_breadth_ge_50: float | None
    alerts: tuple[DiagnosticAlert, ...]
    factor_scores: dict[str, float | None] = field(default_factory=dict)
    factor_observation_dates: dict[str, str | None] = field(default_factory=dict)
    factor_source_dates: dict[str, dict[str, str]] = field(default_factory=dict)
    missing_factors: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly display payload; no implementation-specific objects."""
        result = asdict(self)
        # API presentation metadata derived from the same weights used by
        # the original eight-factor composite, not a duplicate UI formula.
        result["factor_weights"] = dict(FACTOR_WEIGHTS)
        result["factor_contributions"] = {
            name: (None if self.factor_scores.get(name) is None
                   else self.factor_scores[name] * weight)
            for name, weight in FACTOR_WEIGHTS.items()
        }
        return result


def _iso_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _numeric_score(value: Any, label: str) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Invalid {label}: {value!r}") from exc
    if not isfinite(result) or not 0.0 <= result <= 100.0:
        raise ValueError(f"{label} must be finite and between 0 and 100")
    return result


def global_dollar_support_weekly_direction(statistics: Any) -> str | None:
    """Compare current versus previous weekly reported support *stock*.

    Returns 'increasing', 'decreasing', 'unchanged', or None if a comparable
    previous observation isn't available. This is direction, not causation.
    No noise tolerance is imposed; the raw week-over-week amounts should be
    shown alongside direction in any future dashboard implementation.
    """
    prev_swaps = getattr(statistics, "swap_previous_billions", None)
    if prev_swaps is None:
        return None

    cur_fima = getattr(statistics, "fima_repo_billions", None)
    prev_fima = getattr(statistics, "fima_previous_billions", None)
    fima_date = getattr(statistics, "fima_date", None)
    if fima_date is not None and prev_fima is None:
        return None

    current = Decimal(str(statistics.swap_usage_billions)) + Decimal(str(cur_fima or 0))
    previous = Decimal(str(prev_swaps)) + Decimal(str(prev_fima or 0))
    if current > previous:
        return "increasing"
    if current < previous:
        return "decreasing"
    return "unchanged"


def assess_pressure_v1(
    report: Any,
    *,
    global_dollar_weekly_direction: str | None = None,
) -> PressureV1Assessment:
    """Annotate an existing calculate_pressure_score() report, read-only.

    No category or alert is published when factor coverage is incomplete.
    Shadow categories never override the existing production verdict.
    """
    if global_dollar_weekly_direction not in (None, "increasing", "decreasing", "unchanged"):
        raise ValueError("Unsupported global dollar support direction")

    observations = list(report.observations)
    seen: dict[str, Any] = {}
    for obs in observations:
        name = obs.name
        if name not in FACTOR_WEIGHTS:
            raise ValueError(f"Unknown factor in scoring report: {name}")
        if name in seen:
            raise ValueError(f"Duplicate factor in scoring report: {name}")
        seen[name] = obs

    factor_scores: dict[str, float | None] = {}
    factor_observation_dates: dict[str, str | None] = {}
    factor_source_dates: dict[str, dict[str, str]] = {}
    missing = []
    for name in FACTOR_WEIGHTS:
        obs = seen.get(name)
        score = _numeric_score(obs.score, name) if obs is not None else None
        factor_scores[name] = score
        factor_observation_dates[name] = (
            _iso_date(getattr(obs, "observation_date", None)) if obs is not None else None
        )
        source_dates = getattr(obs, "source_dates", {}) if obs is not None else {}
        factor_source_dates[name] = {
            str(key): str(_iso_date(value))
            for key, value in (source_dates or {}).items()
            if value is not None
        }
        if score is None:
            missing.append(name)

    coverage = float(report.composite.coverage)
    if not isfinite(coverage) or not 0.0 <= coverage <= 1.0:
        raise ValueError("Invalid factor coverage")

    raw_composite = getattr(report.composite, "value", None)
    # Do not infer a missing composite by rescaling the available factors.
    complete = coverage >= 1.0 - 1e-9 and not missing and raw_composite is not None
    composite = _numeric_score(raw_composite, "composite") if complete else None

    if not complete:
        return PressureV1Assessment(
            version=CONFIG.version,
            score=None,
            classification="Unavailable",
            coverage=coverage,
            complete=False,
            factor_count_ge_50=None,
            weighted_breadth_ge_50=None,
            alerts=(),
            factor_scores=factor_scores,
            factor_observation_dates=factor_observation_dates,
            factor_source_dates=factor_source_dates,
            missing_factors=tuple(missing),
        )

    assert composite is not None
    classification = (
        "Stressed" if composite >= CONFIG.stressed_min
        else "Watch" if composite >= CONFIG.watch_min
        else "Normal"
    )

    count_ge_50 = sum(score >= CONFIG.multi_factor_min for score in factor_scores.values() if score is not None)
    breadth_ge_50 = sum(
        FACTOR_WEIGHTS[name]
        for name, score in factor_scores.items()
        if score is not None and score >= CONFIG.multi_factor_min
    )

    alerts: list[DiagnosticAlert] = []
    for name in ACUTE_MARKET_CHANNELS:
        score = factor_scores[name]
        if score is not None and score >= CONFIG.acute_market_min:
            alerts.append(DiagnosticAlert(
                code="acute_market_channel",
                title=f"Acute {name}",
                detail=f"{name} severity {score:.2f} / 100 (threshold 80).",
            ))

    if (count_ge_50 >= CONFIG.multi_factor_count_min
            and breadth_ge_50 >= CONFIG.multi_factor_weight_min - 1e-9):
        alerts.append(DiagnosticAlert(
            code="multi_factor_pressure",
            title="Multi-Factor Pressure",
            detail=(f"{count_ge_50} factors score at least 50, representing "
                    f"{breadth_ge_50:.0%} of factor weight. Related channels may overlap."),
        ))

    system = factor_scores["System Liquidity"]
    if system is not None and system >= CONFIG.severe_liquidity_stock_min:
        alerts.append(DiagnosticAlert(
            code="severe_liquidity_stock",
            title="Severe Liquidity-Stock Pressure",
            detail=(f"System Liquidity severity {system:.2f} / 100; "
                    "relative-stock pressure is not proof of reserve inadequacy."),
        ))

    global_dollar = factor_scores["Global Dollar Funding"]
    if global_dollar is not None and global_dollar >= CONFIG.extraordinary_dollar_support_min:
        direction = (f" Weekly outstanding-support direction: {global_dollar_weekly_direction}."
                     if global_dollar_weekly_direction is not None else "")
        alerts.append(DiagnosticAlert(
            code="extraordinary_dollar_support",
            title="Extraordinary Dollar Liquidity Support",
            detail=(f"Global Dollar Funding severity {global_dollar:.2f} / 100. "
                    "Measures outstanding facility use, not necessarily worsening conditions."
                    + direction),
        ))

    return PressureV1Assessment(
        version=CONFIG.version,
        score=composite,
        classification=classification,
        coverage=coverage,
        complete=True,
        factor_count_ge_50=count_ge_50,
        weighted_breadth_ge_50=round(breadth_ge_50, 10),
        alerts=tuple(alerts),
        factor_scores=factor_scores,
        factor_observation_dates=factor_observation_dates,
        factor_source_dates=factor_source_dates,
    )

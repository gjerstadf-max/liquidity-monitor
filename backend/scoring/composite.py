from dataclasses import dataclass
from math import isfinite
from typing import Mapping


FACTOR_WEIGHTS = {
    "Funding Conditions": 0.20,
    "System Liquidity": 0.15,
    "Repo Market Pressure": 0.15,
    "Treasury Intermediation": 0.15,
    "Treasury Market Activity": 0.10,
    "Commercial Paper": 0.08,
    "Bank Funding": 0.10,
    "Global Dollar Funding": 0.07,
}


@dataclass(frozen=True)
class FactorContribution:
    name: str
    weight: float
    severity: float | None
    points: float | None


@dataclass(frozen=True)
class LiquidityPressureScore:
    value: float | None
    coverage: float
    complete: bool
    factors: tuple[FactorContribution, ...]
    missing_factors: tuple[str, ...]


def calculate_liquidity_pressure_score(
    factor_scores: Mapping[str, float | None],
) -> LiquidityPressureScore:
    """
    Calculate the weighted 0-100 liquidity pressure score.

    Higher numbers indicate greater liquidity pressure.

    Missing factors are not assigned zero and do not
    result in a published composite score.
    """

    unknown = set(factor_scores) - set(FACTOR_WEIGHTS)

    if unknown:
        raise ValueError(
            f"Unknown liquidity factors: {sorted(unknown)}"
        )

    contributions = []
    missing = []

    for name, weight in FACTOR_WEIGHTS.items():

        severity = factor_scores.get(name)

        if severity is None:
            missing.append(name)
            points = None

        else:
            severity = float(severity)

            if (
                not isfinite(severity)
                or not 0 <= severity <= 100
            ):
                raise ValueError(
                    f"Invalid severity for {name}: {severity}"
                )

            points = weight * severity

        contributions.append(
            FactorContribution(
                name=name,
                weight=weight,
                severity=severity,
                points=points,
            )
        )

    coverage = sum(
        c.weight
        for c in contributions
        if c.points is not None
    )

    complete = len(missing) == 0

    value = (
        sum(
            c.points
            for c in contributions
            if c.points is not None
        )
        if complete
        else None
    )

    return LiquidityPressureScore(
        value=value,
        coverage=coverage,
        complete=complete,
        factors=tuple(contributions),
        missing_factors=tuple(missing),
    )

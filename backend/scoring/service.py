from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from backend.scoring.composite import (
    FACTOR_WEIGHTS,
    LiquidityPressureScore,
    calculate_liquidity_pressure_score,
)
from backend.scoring.factors import (
    score_funding,
    score_system_liquidity,
    score_repo_market_pressure,
    score_treasury_intermediation,
    score_treasury_market_activity,
    score_commercial_paper,
    score_bank_funding,
    score_global_dollar_funding,
)


@dataclass(frozen=True)
class FactorData:
    score: float
    observation_date: date
    source_dates: dict[str, date]


@dataclass(frozen=True)
class FactorObservation:
    name: str
    score: float | None
    observation_date: date | None
    source_dates: dict[str, date]
    error: str | None = None


@dataclass(frozen=True)
class PressureScoreReport:
    as_of_date: date | None
    composite: LiquidityPressureScore
    observations: tuple[FactorObservation, ...]


def _factor_data(
    score: float,
    source_dates: dict[str, date],
) -> FactorData:
    if not source_dates or any(
        value is None for value in source_dates.values()
    ):
        raise ValueError("Factor source date is missing.")

    return FactorData(
        score=float(score),
        observation_date=min(source_dates.values()),
        source_dates=source_dates,
    )


def _funding(
    as_of_date: date | None,
) -> FactorData:

    from backend.metrics.funding import (
        funding_spread_statistics,
    )

    stats = funding_spread_statistics(
        as_of_date=as_of_date
    )

    return _factor_data(
        score_funding(
            float(stats.current_spread_bp),
            float(stats.zscore_60d),
        ),
        {"funding": stats.observation_date},
    )

def _system_liquidity(
    as_of_date: date | None,
) -> FactorData:
    from backend.metrics.system_liquidity import (
        system_liquidity_history_metrics,
    )

    stats = system_liquidity_history_metrics(
        as_of_date=as_of_date
    )

    return _factor_data(
        score_system_liquidity(
            float(stats.percentile_52_week),
            float(stats.four_week_change_billions),
            float(stats.thirteen_week_change_billions),
        ),
        {"system_liquidity": stats.observation_date},
    )


def _repo(as_of_date: date | None) -> FactorData:
    from backend.metrics.repo_market import repo_market_statistics

    stats = repo_market_statistics(as_of_date=as_of_date)

    return _factor_data(
        score_repo_market_pressure(
            sofr_obfr_bp=float(stats.sofr_obfr.current),
            sofr_tgcr_bp=float(stats.sofr_tgcr.current),
            sofr_bgcr_bp=float(stats.sofr_bgcr.current),
            sofr_iqr_bp=float(stats.sofr_iqr.current),
            sofr_upper_tail_bp=float(
                stats.sofr_upper_tail.current
            ),
        ),
        {"repo": stats.observation_date},
    )


def _treasury_intermediation(
    as_of_date: date | None,
) -> FactorData:
    from backend.signals.treasury_intermediation import (
        build_treasury_intermediation_diagnostics_history,
    )

    history = build_treasury_intermediation_diagnostics_history(
        as_of_date=as_of_date
    )

    if not history:
        raise ValueError(
            "Treasury intermediation history is empty."
        )

    stats = history[-1]

    return _factor_data(
        score_treasury_intermediation(
            balance_sheet_adjustment_z=float(
                stats.balance_sheet_adjustment_z
            ),
            intermediation_load_z=float(
                stats.intermediation_load_z
            ),
            settlement_friction_z=float(
                stats.settlement_friction_z
            ),
        ),
        {"treasury_intermediation": stats.observation_date},
    )

def _treasury_market_activity(
    as_of_date: date | None,
) -> FactorData:

    from backend.signals.treasury_market_activity import (
        build_treasury_market_activity_diagnostics,
    )

    stats = build_treasury_market_activity_diagnostics(
        as_of_date=as_of_date
    )

    # Track the actual dates of the underlying inputs.
    source_dates = {
        "supply_issue": stats.latest_supply_issue_date,
        "absorption_auction": stats.latest_absorption_auction_date,
    }

    missing_sources = [
        name
        for name, source_date in source_dates.items()
        if source_date is None
    ]

    if missing_sources:
        raise ValueError(
            "Treasury Market Activity missing source dates: "
            + ", ".join(missing_sources)
        )

    # Original Treasury scoring formula — unchanged.
    return _factor_data(
        score_treasury_market_activity(
            supply_z_52w=float(stats.supply_z_52w),
            absorption_z=float(stats.absorption_z),
        ),
        source_dates,
    )

def _commercial_paper(
    as_of_date: date | None,
) -> FactorData:
    from backend.metrics.commercial_paper import (
        commercial_paper_statistics,
    )

    stats = commercial_paper_statistics(as_of_date=as_of_date)

    return _factor_data(
        score_commercial_paper(
            float(stats.current_spread_bp)
        ),
        {"commercial_paper": stats.observation_date},
    )


def _bank_funding(
    as_of_date: date | None,
) -> FactorData:
    from backend.metrics.bank_funding import bank_funding_statistics

    stats = bank_funding_statistics(as_of_date=as_of_date)

    return _factor_data(
        score_bank_funding(
            primary_credit_pct_deposits=float(
                stats.primary_credit_pct_deposits
            ),
            small_bank_deposits_4w_pct=float(
                stats.small_bank_deposits_4w_pct
            ),
            small_minus_large_4w_pp=float(
                stats.small_minus_large_4w_pp
            ),
        ),
        {
            "primary_credit": stats.primary_credit_date,
            "deposits": stats.deposit_date,
        },
    )


def _global_dollar_funding(
    as_of_date: date | None,
) -> FactorData:

    from backend.metrics.global_dollar_funding import (
        global_dollar_funding_statistics,
    )

    stats = global_dollar_funding_statistics(
        as_of_date=as_of_date
    )

    # ---------------------------------------------
    # SOURCE DATES
    # ---------------------------------------------

    source_dates = {
        "swaps": stats.swap_date,
    }

    # FIMA does not exist before April 6, 2020.
    # Do not fabricate a source date for that period.
    if stats.fima_date is not None:
        source_dates["fima"] = stats.fima_date

    # ---------------------------------------------
    # SCORE — ORIGINAL FORMULA UNCHANGED
    # ---------------------------------------------

    return _factor_data(
        score_global_dollar_funding(
            swap_usage_billions=float(
                stats.swap_usage_billions
            ),
            fima_repo_billions=float(
                stats.fima_repo_billions
            ),
        ),
        source_dates,
    )

FactorLoader = Callable[[date | None], FactorData]

FACTOR_LOADERS: dict[str, FactorLoader] = {
    "Funding Conditions": _funding,
    "System Liquidity": _system_liquidity,
    "Repo Market Pressure": _repo,
    "Treasury Intermediation": _treasury_intermediation,
    "Treasury Market Activity": _treasury_market_activity,
    "Commercial Paper": _commercial_paper,
    "Bank Funding": _bank_funding,
    "Global Dollar Funding": _global_dollar_funding,
}



# Provisional calendar-day freshness limits.
# Replace with release-aware rules after validation.
MAX_SOURCE_AGE_DAYS = {
    "Funding Conditions": 5,
    "System Liquidity": 14,
    "Repo Market Pressure": 5,
    "Treasury Intermediation": 14,
    "Treasury Market Activity": 5,
    "Commercial Paper": 5,
    "Bank Funding": 14,
    "Global Dollar Funding": 14,
}

CP_MAX_AGE_WEEKDAYS = 6

def validate_factor_freshness(
    name: str,
    data: FactorData,
    cutoff: date,
) -> None:
    """Reject missing, future, or excessively old source dates."""

    for source_name, observation_date in data.source_dates.items():
        # H.8 deposits are released on Friday afternoons,
        # with observations from earlier Wednesdays.
        # This provisional allowance accommodates that lag.
        limit = (
            21
            if name == "Bank Funding" and source_name == "deposits"
            else MAX_SOURCE_AGE_DAYS[name]
        )

        age = (cutoff - observation_date).days

        if age < 0:
            raise ValueError(
                f"{source_name}: future observation "
                f"{observation_date}"
            )

        # Commercial Paper is observed on trading days,
        # and qualifying AA transactions can be intermittent.
        # Provisional weekday rule; holidays are not yet excluded.
        if name == "Commercial Paper":
            from datetime import timedelta

            weekday_age = sum(
                (
                    observation_date + timedelta(days=i)
                ).weekday() < 5
                for i in range(1, age + 1)
            )

            if weekday_age > CP_MAX_AGE_WEEKDAYS:
                raise ValueError(
                    f"{source_name}: stale observation "
                    f"{observation_date} "
                    f"({weekday_age} weekdays; "
                    f"limit {CP_MAX_AGE_WEEKDAYS})"
                )

            continue

        if age > limit:
            raise ValueError(
                f"{source_name}: stale observation "
                f"{observation_date} ({age} days; "
                f"limit {limit})"
            )


def calculate_pressure_score(
    as_of_date: date | None = None,
    *,
    strict: bool = True,
) -> PressureScoreReport:
    """
    Calculate all eight factor scores using existing metrics.

    strict=True:
        Fail immediately if a factor cannot be calculated.

    strict=False:
        Record factor errors, mark those scores unavailable,
        and return a composite with incomplete coverage.

    No missing factor is assigned a score of zero.
    """

    if set(FACTOR_LOADERS) != set(FACTOR_WEIGHTS):
        raise RuntimeError(
            "Scoring loaders do not match composite weights."
        )

    scores: dict[str, float | None] = {}
    observations: list[FactorObservation] = []

    for name in FACTOR_WEIGHTS:
        try:
            data = FACTOR_LOADERS[name](as_of_date)

            if as_of_date is not None:
                future_dates = [
                    source_date
                    for source_date in data.source_dates.values()
                    if source_date > as_of_date
                ]

                if future_dates:
                    raise ValueError(
                        "Source observation is later than "
                        f"requested as-of date {as_of_date}."
                    )

            validate_factor_freshness(
                name,
                data,
                as_of_date or date.today(),
            )

            scores[name] = data.score

            observations.append(
                FactorObservation(
                    name=name,
                    score=data.score,
                    observation_date=data.observation_date,
                    source_dates=data.source_dates,
                )
            )

        except Exception as exc:
            if strict:
                raise RuntimeError(
                    f"Unable to calculate {name}"
                ) from exc

            scores[name] = None

            observations.append(
                FactorObservation(
                    name=name,
                    score=None,
                    observation_date=None,
                    source_dates={},
                    error=f"{type(exc).__name__}: {exc}",
                )
            )

    return PressureScoreReport(
        as_of_date=as_of_date,
        composite=calculate_liquidity_pressure_score(scores),
        observations=tuple(observations),
    )

from datetime import date

import pytest

from backend.scoring.service import (
    FactorData,
    validate_factor_freshness,
)


CUTOFF = date(2026, 11, 11)


def factor_data(source_date):
    return FactorData(
        score=25.0,
        observation_date=source_date,
        source_dates={"test_source": source_date},
    )


def test_recent_daily_data_accepted():
    validate_factor_freshness(
        "Commercial Paper",
        factor_data(date(2026, 11, 9)),
        CUTOFF,
    )


def test_stale_daily_data_rejected():
    with pytest.raises(ValueError, match="stale"):
        validate_factor_freshness(
            "Funding Conditions",
            factor_data(date(2026, 10, 28)),
            CUTOFF,
        )


def test_stale_weekly_data_rejected():
    with pytest.raises(ValueError, match="stale"):
        validate_factor_freshness(
            "System Liquidity",
            factor_data(date(2026, 10, 21)),
            CUTOFF,
        )


def test_future_data_rejected():
    with pytest.raises(ValueError, match="future"):
        validate_factor_freshness(
            "Repo Market Pressure",
            factor_data(date(2026, 11, 12)),
            CUTOFF,
        )


def test_oldest_source_is_checked():
    data = FactorData(
        score=10.0,
        observation_date=date(2026, 10, 21),
        source_dates={
            "swaps": date(2026, 11, 4),
            "fima": date(2026, 10, 21),
        },
    )

    with pytest.raises(ValueError, match="fima"):
        validate_factor_freshness(
            "Global Dollar Funding",
            data,
            CUTOFF,
        )


def test_h8_publication_lag_accepted():
    data = FactorData(
        score=50,
        observation_date=date(2023, 3, 1),
        source_dates={
            "primary_credit": date(2023, 3, 15),
            "deposits": date(2023, 3, 1),
        },
    )

    validate_factor_freshness(
        "Bank Funding", data, date(2023, 3, 17)
    )


def test_primary_credit_limit_remains_14_days():
    data = FactorData(
        score=50,
        observation_date=date(2023, 3, 1),
        source_dates={
            "primary_credit": date(2023, 3, 1),
            "deposits": date(2023, 3, 15),
        },
    )

    with pytest.raises(ValueError, match="primary_credit"):
        validate_factor_freshness(
            "Bank Funding", data, date(2023, 3, 17)
        )


def test_excessive_h8_delay_rejected():
    data = FactorData(
        score=50,
        observation_date=date(2023, 2, 22),
        source_dates={
            "primary_credit": date(2023, 3, 15),
            "deposits": date(2023, 2, 22),
        },
    )

    with pytest.raises(ValueError, match="deposits"):
        validate_factor_freshness(
            "Bank Funding", data, date(2023, 3, 17)
        )

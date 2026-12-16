from datetime import date, datetime
from zoneinfo import ZoneInfo

from backend.services.freshness import (
    _system_publication_date,
    expected_system_liquidity_observation_date,
    is_fed_business_day,
)


ET = ZoneInfo("America/New_York")


def test_carter_mourning_publication_delay():
    assert _system_publication_date(
        date(2025, 1, 8)
    ) == date(2025, 1, 10)


def test_january_10_morning_replay():
    now = datetime(
        2025, 1, 10, 9, 0, tzinfo=ET
    )

    assert expected_system_liquidity_observation_date(
        now=now
    ) == date(2025, 1, 1)


def test_january_10_after_publication():
    now = datetime(
        2025, 1, 10, 18, 0, tzinfo=ET
    )

    assert expected_system_liquidity_observation_date(
        now=now
    ) == date(2025, 1, 8)


def test_normal_fed_operations_on_mourning_day():
    assert is_fed_business_day(
        date(2025, 1, 9)
    ) is True

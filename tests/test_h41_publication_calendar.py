from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.services.freshness import (
    SYSTEM_PUBLICATION_CUTOFF,
    expected_system_liquidity_observation_date,
    system_liquidity_data_freshness,
)

from backend.scoring import system_liquidity_pit as pit
from backend.scoring.system_liquidity_shadow import (
    calculate_system_liquidity_shadow,
)

ET = ZoneInfo("America/New_York")

OLD = date(2026, 12, 16)
NEW = date(2026, 12, 23)
RELEASE = date(2026, 12, 28)


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 12, 24),
        date(2026, 12, 25),
        date(2026, 12, 26),
        date(2026, 12, 27),
        date(2026, 12, 28),
    ],
)
def test_postponed_release_morning(day):
    now = datetime.combine(day, time(9), tzinfo=ET)

    assert expected_system_liquidity_observation_date(
        now=now
    ) == OLD

    assert system_liquidity_data_freshness(
        OLD, now=now
    ).is_current


def test_publication_cutoff():
    cutoff = datetime.combine(
        RELEASE, SYSTEM_PUBLICATION_CUTOFF, tzinfo=ET
    )

    assert expected_system_liquidity_observation_date(
        now=cutoff - timedelta(seconds=1)
    ) == OLD

    assert expected_system_liquidity_observation_date(
        now=cutoff
    ) == NEW

    assert not system_liquidity_data_freshness(
        OLD, now=cutoff
    ).is_current


def test_normal_following_week():
    now = datetime(
        2027, 1, 4, 9, tzinfo=ET
    )

    assert expected_system_liquidity_observation_date(
        now=now
    ) == date(2026, 12, 30)


@pytest.fixture
def data():
    dates = [
        OLD - timedelta(weeks=i)
        for i in range(52)
    ]

    return {
        "reserve_balances": {
            d: Decimal(3000) for d in dates
        },
        "on_rrp": {
            d: Decimal(10) for d in dates
        },
        "tga": {
            d: Decimal(800) for d in dates
        },
        "tga_weekly_average": {
            d: Decimal(800) for d in dates
        },
    }


def test_shadow_before_and_after_release(data):
    before = calculate_system_liquidity_shadow(
        data, RELEASE
    )

    assert before["available"]
    assert before["observation_date"] == OLD.isoformat()
    assert before["observations_used"] == 52

    after = calculate_system_liquidity_shadow(
        data, date(2026, 12, 29)
    )

    assert not after["available"]
    assert after["score"] is None


def test_exact_vintage_before_and_after_release(
    data, monkeypatch
):
    def mock_vintage(session, symbol, as_of_date):
        return list(data[symbol].items())

    monkeypatch.setattr(
        pit,
        "load_exact_vintage_series",
        mock_vintage,
    )

    before = pit.calculate_pit_system_liquidity(
        None, RELEASE
    )

    assert before["observation_date"] == OLD.isoformat()
    assert before["observations_used"] == 52

    with pytest.raises(
        RuntimeError, match="Missing weekly observation"
    ):
        pit.calculate_pit_system_liquidity(
            None, date(2026, 12, 29)
        )
